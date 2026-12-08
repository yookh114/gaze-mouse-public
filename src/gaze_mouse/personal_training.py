"""Explicit, local personal training. Labels come only from displayed targets.

Whole fixation blocks and unseen screen positions are held out; never split
adjacent video frames between training and evaluation. No camera or network API.
"""

from __future__ import annotations

import json
import math
import uuid
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from .benchmark import new_report_path
from .core import BlinkRecovery, FrameObservation

if TYPE_CHECKING:
    from .calibration import CalibrationProfile

FEATURE_COUNT = 10
MAX_SAMPLES_PER_BLOCK = 45
MAX_DATASET_BYTES = 4_000_000
AFFINE_BLEND_WEIGHT = 0.25


class Motion(StrEnum):
    TURN = "turn"
    SHIFT = "shift"

    @property
    def instruction(self) -> str:
        return (
            "점을 보며 고개를 좌우·위아래로 돌리고 살짝 기울여 주세요"
            if self is Motion.TURN
            else "점을 계속 보며 얼굴 위치와 거리를 조금씩 바꿔 주세요"
        )


class ModelFamily(StrEnum):
    LINEAR_RESIDUAL = "linear_residual"
    AFFINE_BLEND = "affine_blend"
    QUADRATIC_RESIDUAL = "quadratic_residual"


@dataclass
class TrainingBlock:
    target: tuple[float, float]
    motion: Motion
    held_out: bool
    samples: list[tuple[float, ...]] = field(default_factory=list)
    observed: int = 0
    excluded: int = 0

    @property
    def usable(self) -> bool:
        return len(self.samples) >= 20 and self.observed > 0 and self.excluded * 2 <= self.observed


def training_features(obs: FrameObservation) -> tuple[float, ...]:
    if len(obs.features) != 8 or obs.face_center is None or len(obs.face_center) != 2:
        raise ValueError("개인 학습에는 얼굴 위치를 지원하는 새 카메라 작업자가 필요합니다.")
    values = (*obs.features, *obs.face_center)
    if (
        any(type(v) not in (int, float) or not math.isfinite(v) for v in values)
        or any(abs(v) > 2 * math.pi for v in values[:8])
        or not 0 < values[7] <= 1
        or any(not 0 <= v <= 1 for v in values[8:])
    ):
        raise ValueError("개인 학습 특징값이 유효하지 않습니다.")
    return values


def _design(values: np.ndarray) -> np.ndarray:
    values = np.atleast_2d(values)
    left, right = np.triu_indices(FEATURE_COUNT)
    return np.column_stack((np.ones(len(values)), values, values[:, left] * values[:, right]))


@dataclass
class PersonalCorrection:
    mean: list
    scale: list
    coefficients: list
    lower: list
    upper: list
    alpha: float
    dataset_id: str
    feature_version: int = 1

    def validate(self) -> None:
        if (
            type(self.feature_version) is not int
            or self.feature_version not in (1, 2)
            or type(self.dataset_id) is not str
            or len(self.dataset_id) != 32
            or any(c not in "0123456789abcdef" for c in self.dataset_id)
            or type(self.alpha) not in (int, float)
            or self.alpha not in (0.01, 0.1, 1.0)
        ):
            raise ValueError("개인 모델 형식이 유효하지 않습니다.")
        for value, shape in (
            (self.mean, (FEATURE_COUNT,)),
            (self.scale, (FEATURE_COUNT,)),
            (self.lower, (FEATURE_COUNT,)),
            (self.upper, (FEATURE_COUNT,)),
            (self.coefficients, (66, 2)),
        ):
            array = np.asarray(value)
            if array.shape != shape or array.dtype.kind not in "fi" or not np.isfinite(array).all():
                raise ValueError("개인 모델 값이 유효하지 않습니다.")
        if self.feature_version == 2 and (
            self.alpha != 1.0 or np.any(np.asarray(self.coefficients)[FEATURE_COUNT + 1 :])
        ):
            raise ValueError("선형 혼합 모델에 유효하지 않은 계수가 있습니다.")
        if (
            min(self.scale) <= 0
            or np.any(np.asarray(self.lower) >= self.upper)
            or np.any(np.asarray(self.mean) < self.lower)
            or np.any(np.asarray(self.mean) > self.upper)
        ):
            raise ValueError("개인 모델 학습 범위가 유효하지 않습니다.")

    def supports(self, values: np.ndarray) -> np.ndarray:
        return ((values >= self.lower) & (values <= self.upper)).all(axis=-1)

    def predict(self, values: np.ndarray, *, check_range: bool = True) -> np.ndarray:
        values = np.asarray(values, dtype=float)
        if values.shape[-1:] != (FEATURE_COUNT,) or not np.isfinite(values).all():
            raise ValueError("개인 모델 입력이 유효하지 않습니다.")
        if check_range and not np.all(self.supports(values)):
            hint = "학습할 때의 자세로 돌아간 뒤 재개하세요."
            if values.ndim == 1:
                outside = (values < self.lower) | (values > self.upper)
                if outside[7]:
                    position = (
                        "카메라에 조금 더 가까이"
                        if values[7] < self.lower[7]
                        else "카메라에서 조금 더 멀리"
                    )
                    hint = f"정면을 보고 얼굴을 {position} 옮겨 주세요."
                elif outside[8:].any():
                    hint = "카메라 미리보기에서 얼굴을 학습할 때의 위치에 맞춰 주세요."
                elif outside[4:7].any():
                    hint = "고개를 학습할 때의 방향과 기울기로 돌려 주세요."
                else:
                    hint = "화면 가운데를 잠시 바라본 뒤 다시 시도하세요."
            raise ValueError(f"학습한 자세 범위를 벗어났습니다. {hint}")
        return _design((values - self.mean) / self.scale) @ np.asarray(self.coefficients)

    def combine(self, baseline, values, *, check_range: bool = True) -> np.ndarray:
        estimate = self.predict(values, check_range=check_range)
        if self.feature_version == 2:
            return (1 - AFFINE_BLEND_WEIGHT) * baseline + AFFINE_BLEND_WEIGHT * estimate
        return baseline + estimate


def _fit(values, labels, groups, alpha, dataset_id, family: ModelFamily) -> PersonalCorrection:
    # Every fixation has equal total influence, even when its camera rate differs.
    _, inverse, count = np.unique(groups, return_inverse=True, return_counts=True)
    weights = 1.0 / count[inverse]
    mean = np.average(values, axis=0, weights=weights)
    variance = np.average((values - mean) ** 2, axis=0, weights=weights)
    scale = np.maximum(np.sqrt(variance), 1e-4 if family is ModelFamily.AFFINE_BLEND else 0.005)
    design = _design((values - mean) / scale)
    if family is not ModelFamily.QUADRATIC_RESIDUAL:
        design = design[:, : FEATURE_COUNT + 1]
    penalty = np.eye(design.shape[1]) * alpha
    penalty[0, 0] = 0
    coefficients = np.linalg.solve(
        design.T @ (design * weights[:, None]) + penalty,
        design.T @ (labels * weights[:, None]),
    )
    coefficients = np.pad(coefficients, ((0, 66 - len(coefficients)), (0, 0)))
    low, high = values.min(axis=0), values.max(axis=0)
    margin = np.maximum((high - low) * 0.25, 0.01)
    model = PersonalCorrection(
        mean.tolist(),
        scale.tolist(),
        coefficients.tolist(),
        (low - margin).tolist(),
        (high + margin).tolist(),
        alpha,
        dataset_id,
        feature_version=2 if family is ModelFamily.AFFINE_BLEND else 1,
    )
    model.validate()
    return model


def _metrics(errors, groups) -> dict:
    # Descriptive percentiles with equal weight per fixation, not independent trials.
    block_metrics = [
        np.percentile(errors[groups == group], [50, 90]).tolist() for group in np.unique(groups)
    ]
    return {
        "sample_count": len(errors),
        "block_count": len(block_metrics),
        "median_block_error_px": float(np.median([m[0] for m in block_metrics])),
        "median_block_p90_px": float(np.median([m[1] for m in block_metrics])),
        "worst_block_p90_px": float(max(m[1] for m in block_metrics)),
    }


def fit_personal_model(
    blocks: list[TrainingBlock], baseline: CalibrationProfile, dataset_id: str
) -> tuple[CalibrationProfile | None, dict]:
    """Select a family and penalty using training targets, then evaluate once on holdouts."""
    if baseline.personal is not None:
        raise ValueError("새 개인 학습 전에는 기본 보정을 진행하세요.")
    train = [b for b in blocks if not b.held_out]
    held = [b for b in blocks if b.held_out]
    if (
        len({b.target for b in train}) < 25
        or len({b.target for b in held}) < 16
        or {b.target for b in train} & {b.target for b in held}
        or any(not b.usable for b in blocks)
        or any({b.motion for b in part} != set(Motion) for part in (train, held))
    ):
        raise ValueError("각 점의 유효 표본이 부족하거나 학습·비교 구간이 분리되지 않았습니다.")

    def arrays(part):
        values, targets, groups = [], [], []
        for index, block in enumerate(part):
            values.extend(block.samples)
            targets.extend([block.target] * len(block.samples))
            groups.extend([index] * len(block.samples))
        x, y, g = np.array(values, dtype=float), np.array(targets, dtype=float), np.array(groups)
        if x.shape != (len(y), FEATURE_COUNT) or not np.isfinite(x).all():
            raise ValueError("개인 학습 표본이 유효하지 않습니다.")
        original = np.array([baseline.predict_unclipped(row[:8]) for row in x])
        return x, y, g, original

    x, y, groups, original = arrays(train)
    # A static face cannot identify motion compensation; do not fabricate it.
    spread = np.percentile(x, 90, axis=0) - np.percentile(x, 10, axis=0)
    if np.any(spread[[4, 5, 6, 7, 8, 9]] < [0.06, 0.06, 0.04, 0.015, 0.025, 0.025]):
        raise ValueError("머리 방향·얼굴 위치·거리 변화 표본이 부족합니다. 기존 보정을 유지합니다.")
    # Target grouping keeps both motion blocks of a point in the same inner fold.
    targets = sorted({b.target for b in train})
    folds = np.array([targets.index(b.target) % 5 for b in train])[groups]
    candidates = []
    for family in ModelFamily:
        labels = y if family is ModelFamily.AFFINE_BLEND else y - original
        alphas = (1.0,) if family is ModelFamily.AFFINE_BLEND else (0.01, 0.1, 1.0)
        for alpha in alphas:
            errors = np.zeros(len(x))
            for fold in range(5):
                keep = folds != fold
                model = _fit(x[keep], labels[keep], groups[keep], alpha, dataset_id, family)
                estimate = model.combine(original[~keep], x[~keep], check_range=False)
                errors[~keep] = np.linalg.norm(estimate - y[~keep], axis=1)
            metrics = _metrics(errors, groups)
            score = metrics["median_block_error_px"] + 0.25 * metrics["worst_block_p90_px"]
            candidates.append((score, family, alpha))
    best_score = min(item[0] for item in candidates)
    # Prefer a simpler model when their training-validation scores are within two pixels.
    _, family, alpha = min(
        (item for item in candidates if item[0] <= best_score + 2),
        key=lambda item: (item[1] is ModelFamily.QUADRATIC_RESIDUAL, item[0]),
    )
    labels = y if family is ModelFamily.AFFINE_BLEND else y - original
    model = _fit(x, labels, groups, alpha, dataset_id, family)

    hx, hy, hg, old = arrays(held)
    # Include out-of-range predictions in the error report; never discard bad errors.
    before_errors = np.linalg.norm(old - hy, axis=1)
    after_errors = np.linalg.norm(model.combine(old, hx, check_range=False) - hy, axis=1)
    before, after = _metrics(before_errors, hg), _metrics(after_errors, hg)
    outside_ratio = float(np.mean(~model.supports(hx)))
    by_motion = {}
    for motion in Motion:
        keep = np.array([b.motion is motion for b in held])[hg]
        by_motion[motion.value] = {
            "before": _metrics(before_errors[keep], hg[keep]),
            "after": _metrics(after_errors[keep], hg[keep]),
        }
    eligible = bool(
        outside_ratio <= 0.10
        and after["median_block_error_px"] + 2 <= before["median_block_error_px"] * 0.90
        and after["median_block_p90_px"] + 2 <= before["median_block_p90_px"] * 0.90
        and after["worst_block_p90_px"] <= before["worst_block_p90_px"] + 2
        and all(
            m["after"]["median_block_p90_px"] <= m["before"]["median_block_p90_px"]
            for m in by_motion.values()
        )
    )
    report = {
        "kind": "personal-training-comparison",
        "version": 1,
        "dataset_id": dataset_id,
        "eligible": eligible,
        "metric": "equal_fixation_block_percentiles_unclipped_px",
        "split": "unseen_target_positions_and_whole_motion_blocks",
        "training_samples": len(x),
        "validation_samples": len(hx),
        "alpha": alpha,
        "model_family": family.value,
        "before": before,
        "after": after,
        "by_motion": by_motion,
        "outside_training_range_ratio": outside_ratio,
        "release_pass": False,
    }
    # Do not refit on validation samples after passing: the evaluated model is the one saved.
    profile = replace(baseline, version=5, personal=model) if eligible else None
    return profile, report


class PersonalTrainingSession:
    """82 x 5s optional collection; samples capped at 10Hz, no repeated daily setup."""

    fixation_seconds = 5.0
    settle_seconds = 1.0
    assist = True

    def __init__(self, baseline: CalibrationProfile):
        if baseline.personal is not None:
            raise ValueError("새 개인 학습 전에는 9점 또는 25점 기본 보정을 진행하세요.")
        self.baseline = replace(baseline)
        self.width, self.height, self.camera = baseline.width, baseline.height, baseline.camera
        self.dataset_id = uuid.uuid4().hex
        self.created = datetime.now(timezone.utc).isoformat()
        self.blocks = []
        for held_out, fractions in (
            (False, (0.10, 0.30, 0.50, 0.70, 0.90)),
            (True, (0.20, 0.40, 0.60, 0.80)),
        ):
            for motion in Motion:
                targets = [(x, y) for y in fractions for x in fractions]
                # A deterministic interleaving avoids always correlating time and x/y.
                order = np.random.default_rng(20261105 + int(held_out)).permutation(len(targets))
                for index in order:
                    x, y = targets[index]
                    self.blocks.append(
                        TrainingBlock(
                            (x * (self.width - 1), y * (self.height - 1)),
                            motion,
                            held_out,
                        )
                    )
        self.targets = [b.target for b in self.blocks]
        self.index = 0
        self.progress = 0.0
        self.started: float | None = None
        self.last_clock: float | None = None
        self.last_timestamp: float | None = None
        self.last_sample: float | None = None
        self.retrying_block = False
        self.aborted = False
        self._retained_indices: frozenset[int] = frozenset()
        self.recovery = BlinkRecovery()  # No position gate that selects only good baseline errors.

    @property
    def complete(self) -> bool:
        return not self.aborted and self.index == len(self.blocks)

    @property
    def retained_count(self) -> int:
        return len(self._retained_indices)

    @property
    def guidance(self) -> str:
        block = self.blocks[min(self.index, len(self.blocks) - 1)]
        phase = "비교 표본" if block.held_out else "학습 표본"
        status = " · 표본 부족으로 다시 수집" if self.retrying_block else ""
        return (
            f"개인 시선 학습 · {phase} {self.index + 1}/{len(self.blocks)}{status}\n"
            f"{block.motion.instruction}\n"
            "무리하지 마세요 · 입 벌리기 1초 또는 F9로 취소"
        )

    def advance(self, now: float) -> bool:
        if type(now) not in (int, float) or not math.isfinite(now) or now < 0:
            raise ValueError("개인 학습 시각이 유효하지 않습니다.")
        if self.aborted or self.complete:
            return self.complete
        if self.last_clock is not None and now < self.last_clock:
            raise ValueError("개인 학습 시계가 역행했습니다.")
        self.last_clock = now
        if self.started is None:
            self.started = now
        elapsed = now - self.started
        self.progress = min(1.0, elapsed / self.fixation_seconds)
        if elapsed >= self.fixation_seconds:
            block = self.blocks[self.index]
            if not block.usable and not self.retrying_block:
                block.samples.clear()
                block.observed = block.excluded = 0
                self.retrying_block = True
            else:
                self.index += 1
                while self.index in self._retained_indices:
                    self.index += 1
                self.retrying_block = False
            self.started = now
            self.last_sample = None
            self.progress = 0.0
            self.recovery.reset()
        return self.complete

    def feed(self, obs: FrameObservation) -> None:
        if self.aborted or self.complete or self.started is None:
            return
        timestamp = obs.timestamp
        if (
            not math.isfinite(timestamp)
            or timestamp < self.started
            or timestamp > self.last_clock
            or (self.last_timestamp is not None and timestamp <= self.last_timestamp)
        ):
            return
        self.last_timestamp = timestamp
        block = self.blocks[self.index]
        if (
            obs.confidence < 0.6
            or obs.mouth_open >= 0.55
            or obs.face_center is None
            or len(obs.features) != 8
        ):
            self.recovery.reset()
            ready = False
        else:
            ready = self.recovery.update(obs, self.baseline.eye_threshold)
        if timestamp - self.started < self.settle_seconds:
            return
        block.observed += 1
        if not ready:
            block.excluded += 1
            return
        values = training_features(obs)
        if (self.last_sample is not None and timestamp - self.last_sample < 0.099) or len(
            block.samples
        ) >= MAX_SAMPLES_PER_BLOCK:
            return
        block.samples.append(values)
        self.last_sample = timestamp

    def dataset(self) -> dict:
        return {
            "kind": "personal-training-samples",
            "version": 1,
            "dataset_id": self.dataset_id,
            "created_utc": self.created,
            "complete": self.complete,
            "aborted": self.aborted,
            "camera": self.camera,
            "width": self.width,
            "height": self.height,
            "feature_schema": "eye_xy_both_yaw_pitch_roll_face_scale_center_xy_v1",
            "label_source": "displayed_target_user_fixation_assumed",
            "baseline": asdict(self.baseline),
            "blocks": [asdict(b) for b in self.blocks],
            "video_saved": False,
            "network_used": False,
        }

    def save(self, directory: Path) -> Path:
        if len(list(directory.glob("personal-training-*.json"))) >= 5:
            raise ValueError(
                "학습 표본이 5개 저장되어 있습니다. 불필요한 표본을 삭제한 뒤 수집하세요."
            )
        encoded = json.dumps(self.dataset(), ensure_ascii=False, allow_nan=False).encode("utf-8")
        if len(encoded) > MAX_DATASET_BYTES:
            raise ValueError("개인 학습 자료가 저장 용량 제한을 초과했습니다.")
        path = new_report_path(directory / f"personal-training-{self.dataset_id}.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(encoded)
        return path

    @classmethod
    def load(cls, path: Path, *, camera: int, width: int, height: int) -> PersonalTrainingSession:
        """Load a completed dataset for offline fitting."""
        return cls._load(path, camera=camera, width=width, height=height, resume=False)

    @classmethod
    def resume(cls, path: Path, *, baseline: CalibrationProfile) -> PersonalTrainingSession:
        """Reuse valid blocks from a saved collection with the same active baseline."""
        session = cls._load(
            path, camera=baseline.camera, width=baseline.width, height=baseline.height, resume=True
        )
        if session.baseline != baseline:
            raise ValueError("표본 수집에 사용한 기존 보정이 현재 보정과 다릅니다.")
        return session

    @classmethod
    def _load(
        cls, path: Path, *, camera: int, width: int, height: int, resume: bool
    ) -> PersonalTrainingSession:
        from .calibration import CalibrationProfile

        if any(p.is_symlink() or p.is_junction() for p in (path, *path.parents)):
            raise ValueError("연결된 경로의 학습 표본은 읽지 않습니다.")
        with path.open("rb") as stream:
            encoded = stream.read(MAX_DATASET_BYTES + 1)
        if len(encoded) > MAX_DATASET_BYTES:
            raise ValueError("개인 학습 자료가 저장 용량 제한을 초과했습니다.")

        def unique(pairs):
            data = dict(pairs)
            if len(data) != len(pairs):
                raise ValueError("학습 파일에 중복된 필드가 있습니다.")
            return data

        try:
            data = json.loads(encoded, object_pairs_hook=unique)
            profile = CalibrationProfile.from_data(data["baseline"], camera, width, height)
            session = cls(profile)
            expected = session.dataset()
            if (
                set(data) != set(expected)
                or type(data["version"]) is not int
                or data["version"] != 1
                or type(data["complete"]) is not bool
                or type(data["aborted"]) is not bool
                or (data["complete"] and data["aborted"])
                or (not resume and not data["complete"])
                or data["video_saved"] is not False
                or data["network_used"] is not False
                or any(type(data[k]) is not int for k in ("camera", "width", "height"))
                or any(
                    data[k] != expected[k]
                    for k in (
                        "kind",
                        "camera",
                        "width",
                        "height",
                        "feature_schema",
                        "label_source",
                    )
                )
                or type(data["dataset_id"]) is not str
                or len(data["dataset_id"]) != 32
                or any(c not in "0123456789abcdef" for c in data["dataset_id"])
                or not isinstance(data["blocks"], list)
                or len(data["blocks"]) != len(session.blocks)
            ):
                raise ValueError("완료된 개인 학습 파일 형식과 화면·카메라가 일치해야 합니다.")
            created = datetime.fromisoformat(data["created_utc"])
            if created.utcoffset() is None or created.utcoffset().total_seconds() != 0:
                raise ValueError("학습 표본의 시각 형식이 유효하지 않습니다.")
            for value, block in zip(data["blocks"], session.blocks, strict=True):
                if (
                    set(value) != set(asdict(block))
                    or value["target"] != list(block.target)
                    or value["motion"] != block.motion.value
                    or value["held_out"] is not block.held_out
                    or type(value["observed"]) is not int
                    or not 0 <= value["observed"] <= 1_000_000
                    or type(value["excluded"]) is not int
                    or not 0 <= value["excluded"] <= value["observed"]
                    or not isinstance(value["samples"], list)
                    or len(value["samples"]) > MAX_SAMPLES_PER_BLOCK
                    or len(value["samples"]) > value["observed"] - value["excluded"]
                ):
                    raise ValueError("개인 학습의 표적·구간·표본 수가 유효하지 않습니다.")
                for row in value["samples"]:
                    if not isinstance(row, list) or len(row) != FEATURE_COUNT:
                        raise ValueError("개인 학습 표본 형식이 유효하지 않습니다.")
                    block.samples.append(
                        training_features(
                            FrameObservation(
                                0,
                                1,
                                tuple(row[:8]),
                                face_center=tuple(row[8:]),
                            )
                        )
                    )
                block.observed, block.excluded = value["observed"], value["excluded"]
            if resume:
                retained = frozenset(i for i, block in enumerate(session.blocks) if block.usable)
                if len(retained) == len(session.blocks):
                    raise ValueError(
                        "모든 구간의 표본이 충분합니다. 저장한 표본으로 다시 학습하세요."
                    )
                if not retained:
                    raise ValueError("재사용할 수 있는 표본 구간이 없습니다. 새 수집을 시작하세요.")
                session._retained_indices = retained
                for index, block in enumerate(session.blocks):
                    if index not in retained:
                        block.samples.clear()
                        block.observed = block.excluded = 0
                session.index = next(i for i in range(len(session.blocks)) if i not in retained)
                # A resumed run gets its own file so an earlier capture survives any retry.
                return session
            if any(len(block.samples) < 20 for block in session.blocks):
                raise ValueError("개인 학습의 구간별 표본 수가 부족합니다.")
            session.dataset_id, session.created = data["dataset_id"], data["created_utc"]
            session.index = len(session.blocks)
            return session
        except (TypeError, KeyError, RecursionError, AttributeError) as exc:
            raise ValueError("개인 학습 파일을 읽지 못했습니다.") from exc

    def finish(self) -> tuple[CalibrationProfile | None, dict]:
        if not self.complete:
            raise ValueError("개인 학습의 모든 표본 구간이 끝나지 않았습니다.")
        return fit_personal_model(self.blocks, self.baseline, self.dataset_id)
