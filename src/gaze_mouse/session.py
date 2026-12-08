"""UI-independent calibration and selection state."""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from enum import Enum, IntEnum, auto

import numpy as np

from .calibration import CalibrationProfile
from .core import ClickPath, FrameObservation, GestureEvent, TargetCandidate


@dataclass
class PendingClick:
    target: TargetCandidate
    event: GestureEvent
    requested: float
    window: int
    gaze: tuple[float, float]
    generation: int | None = None
    path: ClickPath = ClickPath.LOCAL


class CalibrationKind(IntEnum):
    STARTUP = 18
    MANUAL = 9
    PRECISION = 25

    @property
    def label(self) -> str:
        return "정밀 보정 · 25점" if self is CalibrationKind.PRECISION else f"{self.value}점 보정"


class CalibrationPhase(Enum):
    COLLECT = auto()
    VERIFY = auto()
    RETAKE = auto()
    DONE = auto()


class CalibrationSession:
    verification_median_limit_px = 44
    verification_p90_limit_px = 88

    def __init__(
        self,
        width: int,
        height: int,
        camera: int,
        *,
        kind: CalibrationKind = CalibrationKind.STARTUP,
        assist: bool = False,
    ):
        if not isinstance(kind, CalibrationKind):
            raise ValueError("지원하지 않는 보정 방식입니다.")
        self.width, self.height, self.camera = width, height, camera
        self.kind = kind
        self.assist = assist
        self.settle_seconds = 0.8 if assist else 0.6
        self.sample_seconds = 1.6 if assist else 0.8
        if kind is CalibrationKind.PRECISION:
            columns = rows = (0.1, 0.3, 0.5, 0.7, 0.9)
        else:
            columns = (
                (0.10, 0.26, 0.42, 0.58, 0.74, 0.90)
                if kind is CalibrationKind.STARTUP
                else (0.12, 0.5, 0.88)
            )
            rows = (0.12, 0.5, 0.88)
        fractions = [
            (x, y)
            for row, y in enumerate(rows)
            for x in (columns if row % 2 == 0 else tuple(reversed(columns)))
        ]
        self.targets = [(x * (width - 1), y * (height - 1)) for x, y in fractions]
        self._original_targets = tuple(self.targets)
        self.index = 0
        self.started: float | None = None
        self.samples: list[tuple] = []
        self.features: list = []
        self.labels: list = []
        self.open_eyes: list[float] = []
        self.progress = 0.0
        self.last_timestamp: float | None = None
        self.phase = CalibrationPhase.COLLECT
        self._profile: CalibrationProfile | None = None
        self._failure: str | None = None
        self._retaken = False
        self._verification: list[tuple[float, float]] = []

    @property
    def independent_error(self) -> tuple[float, float] | None:
        if not self._verification:
            return None
        medians, p90s = zip(*self._verification, strict=True)
        return float(np.median(medians)), max(p90s)

    @property
    def guidance(self) -> str:
        label = {
            CalibrationPhase.VERIFY: "보정 정확도 확인 · 별도 지점",
            CalibrationPhase.RETAKE: "오차가 큰 구역 다시 보정",
        }.get(self.phase, self.kind.label)
        return (
            f"{label} · {min(self.index + 1, len(self.targets))}/{len(self.targets)}"
            f"{' · 보정 도움' if self.assist else ''}\n"
            "화면과 눈 약 50–100cm · 보정 중 거리와 자세 유지\n"
            "입 벌리기 1초로 취소 · F9 정지"
        )

    def feed(self, obs: FrameObservation) -> bool:
        if self.phase is CalibrationPhase.DONE:
            return True
        if self.index >= len(self.targets):
            return True
        if self.last_timestamp is not None and not 0 < obs.timestamp - self.last_timestamp <= 0.25:
            self.started = None
            self.samples.clear()
            self.progress = 0
        self.last_timestamp = obs.timestamp
        eyes = [
            obs.eye_open,
            *[v for v in (obs.left_eye_open, obs.right_eye_open) if v is not None],
        ]
        if obs.confidence < 0.6 or min(eyes) < 0.17 or len(obs.features) != 8:
            self.started = None
            self.samples.clear()
            self.progress = 0
            return False
        if self.started is None:
            self.started = obs.timestamp
        elapsed = obs.timestamp - self.started
        self.progress = min(1, max(0, (elapsed - self.settle_seconds) / self.sample_seconds))
        if elapsed >= self.settle_seconds:
            self.samples.append(obs.features)
            if self.phase is not CalibrationPhase.VERIFY:
                self.open_eyes.append(obs.eye_open)
        if elapsed < self.settle_seconds + self.sample_seconds or len(self.samples) < 12:
            return False
        values = np.asarray(self.samples)
        target = self.targets[self.index]
        if self.phase is CalibrationPhase.VERIFY:
            # Measure every accepted frame. Filtering feature outliers here would hide cursor misses.
            assert self._profile is not None
            predictions = [self._profile.predict_unclipped(row) for row in values]
            errors = np.linalg.norm(np.asarray(predictions) - target, axis=1)
            self._verification.append(tuple(float(v) for v in np.percentile(errors, (50, 90))))
        else:
            median = np.median(values, axis=0)
            mad = np.maximum(np.median(abs(values - median), axis=0), 1e-4)
            good = values[(abs(values - median) <= 4 * mad).all(axis=1)]
            if len(good) < 8:
                self.started = None
                self.samples.clear()
                return False
            if self.phase is CalibrationPhase.RETAKE:
                rows = [
                    (x, y) for x, y in zip(self.features, self.labels, strict=True) if y != target
                ]
                self.features = [x for x, _ in rows]
                self.labels = [y for _, y in rows]
            self.features.extend(good.tolist())
            self.labels.extend([target] * len(good))
        self.index += 1
        self.started = None
        self.samples.clear()
        self.progress = 0
        if self.index < len(self.targets):
            return False
        if self.kind is not CalibrationKind.PRECISION:
            return True
        try:
            self._advance_precision()
        except ValueError as exc:
            self._failure = str(exc)
            self.phase = CalibrationPhase.DONE
        return self.phase is CalibrationPhase.DONE

    def _advance_precision(self) -> None:
        if self.phase in (CalibrationPhase.COLLECT, CalibrationPhase.RETAKE):
            self._profile = self._fit()
            # Both verification grids are offset from all training targets; the retry
            # checks the refitted model at new screen locations, including unchanged regions.
            axes = (0.22, 0.56, 0.82) if self._retaken else (0.18, 0.44, 0.78)
            self.targets = [
                (x * (self.width - 1), y * (self.height - 1)) for y in axes for x in axes
            ]
            self._verification.clear()
            self.phase = CalibrationPhase.VERIFY
        else:
            failed = [
                target
                for target, (middle, p90) in zip(self.targets, self._verification, strict=True)
                if middle > self.verification_median_limit_px
                or p90 > self.verification_p90_limit_px
            ]
            if not failed:
                self.phase = CalibrationPhase.DONE
                return
            if self._retaken:
                raise ValueError(
                    f"새 검증 지점 {len(failed)}곳의 오차가 컸습니다. 기존 보정을 유지합니다."
                )
            self.targets = list(
                dict.fromkeys(
                    min(self._original_targets, key=lambda point: math.dist(point, target))
                    for target in failed
                )
            )
            self._retaken = True
            self.phase = CalibrationPhase.RETAKE
        self.index = 0

    def finish(self) -> CalibrationProfile:
        if self.kind is CalibrationKind.PRECISION:
            if self._failure is not None:
                raise ValueError(self._failure)
            if self.phase is not CalibrationPhase.DONE or self._profile is None:
                raise ValueError("보정과 별도 지점 확인이 완료되지 않았습니다.")
            return self._profile
        if self.index != len(self.targets):
            raise ValueError("보정이 완료되지 않았습니다.")
        return self._fit()

    def _fit(self) -> CalibrationProfile:
        threshold = float(np.clip(np.median(self.open_eyes) * 0.65, 0.12, 0.24))
        return CalibrationProfile.fit(
            self.features, self.labels, self.camera, self.width, self.height, threshold
        )


class DwellSelector:
    def __init__(self, seconds: float = 0.8):
        self.seconds = seconds
        self.current = None
        self.started: float | None = 0.0
        self.latched = False

    def interrupt(self) -> None:
        # A blink cancels unfinished dwell, but must not re-arm a held button.
        self.started = None

    def latch_current(self) -> None:
        self.interrupt()
        self.latched = self.current is not None

    def update(self, identity, now: float) -> bool:
        if identity != self.current:
            self.current, self.started, self.latched = identity, now, False
        elif self.started is None:
            self.started = now
        if identity is not None and now - self.started >= self.seconds and not self.latched:
            self.latched = True
            return True
        return False


class CandidateDwellTracker:
    """Continuous local dwell, reset on exit, stale samples or changed control state."""

    def __init__(self):
        self._inside: dict[tuple, float] = {}
        self._previous: float | None = None

    def reset(self) -> None:
        self._inside.clear()
        self._previous = None

    def update(
        self,
        candidates: list[TargetCandidate],
        gaze: tuple[float, float] | None,
        now: float,
    ) -> list[TargetCandidate]:
        if type(now) not in (int, float) or not math.isfinite(now) or now < 0:
            raise ValueError("invalid_candidate_dwell_time")
        if gaze is not None and (
            len(gaze) != 2
            or any(type(value) not in (int, float) or not math.isfinite(value) for value in gaze)
        ):
            raise ValueError("invalid_candidate_dwell_gaze")
        if gaze is None or (self._previous is not None and not 0 <= now - self._previous <= 0.25):
            self.reset()
        inside, result = {}, []
        for candidate in candidates:
            duration = 0.0
            if (
                gaze is not None
                and candidate.enabled
                and candidate.visible
                and not candidate.protected
                and candidate.rect.contains(gaze)
            ):
                identity = candidate.ui_identity()
                since = self._inside.get(identity, now)
                inside[identity] = since
                duration = now - since
            result.append(replace(candidate, dwell=duration))
        self._inside, self._previous = inside, now
        return result


def stable_origin(origin, point, radius=25):
    return origin is not None and math.dist(origin, point) <= radius
