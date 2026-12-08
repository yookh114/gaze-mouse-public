"""Accuracy measurement: validation fixations, aggregate metrics only.

Does not mutate calibration profiles or shared pointer filters. Never stores video
frames or raw landmark features.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import IntEnum
from pathlib import Path
from statistics import median

from .benchmark import new_report_path
from .calibration import CalibrationProfile, bound_to_screen
from .core import BlinkRecovery, FrameObservation, OneEuroFilter

FILTER_RECOVERY_POLICY = (
    "reset_on_tracking_loss_model_rejection_or_gap_over_250ms_keep_on_eye_closure"
)

# Known calibration grid fractions (for holdout labeling only; not used to fit).
_CALIBRATION_FRACTIONS = frozenset(
    {
        (0.10, 0.12),
        (0.10, 0.5),
        (0.10, 0.88),
        (0.12, 0.12),
        (0.12, 0.5),
        (0.12, 0.88),
        (0.26, 0.12),
        (0.26, 0.5),
        (0.26, 0.88),
        (0.42, 0.12),
        (0.42, 0.5),
        (0.42, 0.88),
        (0.5, 0.12),
        (0.5, 0.5),
        (0.5, 0.88),
        (0.58, 0.12),
        (0.58, 0.5),
        (0.58, 0.88),
        (0.74, 0.12),
        (0.74, 0.5),
        (0.74, 0.88),
        (0.88, 0.12),
        (0.88, 0.5),
        (0.88, 0.88),
        (0.90, 0.12),
        (0.90, 0.5),
        (0.90, 0.88),
        *((x, y) for x in (0.1, 0.3, 0.5, 0.7, 0.9) for y in (0.1, 0.3, 0.5, 0.7, 0.9)),
    }
)


class AccuracyKind(IntEnum):
    SPARSE = 9
    MEDIUM = 16
    DENSE = 25

    @property
    def label(self) -> str:
        return f"정확도 측정 · {self.value}점"


def validation_fractions(kind: AccuracyKind) -> list[tuple[float, float]]:
    """Grid fractions distinct from calibration layouts where possible (holdouts included)."""
    if kind is AccuracyKind.SPARSE:
        columns = rows = (0.2, 0.5, 0.8)
    elif kind is AccuracyKind.MEDIUM:
        columns = rows = (0.14, 0.38, 0.62, 0.86)
    elif kind is AccuracyKind.DENSE:
        columns = rows = (0.18, 0.34, 0.5, 0.66, 0.82)
    else:
        raise ValueError("지원하지 않는 정확도 측정 방식입니다.")
    return [
        (x, y)
        for row, y in enumerate(rows)
        for x in (columns if row % 2 == 0 else tuple(reversed(columns)))
    ]


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return float(ordered[0])
    rank = (len(ordered) - 1) * pct / 100
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return float(ordered[low])
    weight = rank - low
    return float(ordered[low] * (1 - weight) + ordered[high] * weight)


def _yaw_bin(yaw: float) -> str:
    if yaw < -0.2:
        return "left"
    if yaw > 0.2:
        return "right"
    return "center"


def _pitch_bin(pitch: float) -> str:
    if pitch < -0.2:
        return "up"
    if pitch > 0.2:
        return "down"
    return "center"


def _distance_bin(scale: float) -> str:
    if scale >= 0.16:
        return "near"
    if scale >= 0.11:
        return "mid"
    return "far"


def _axis_stats(errors: list[float], dx: list[float], dy: list[float]) -> dict:
    return {
        "sample_count": len(errors),
        "error_median_px": round(median(errors), 3) if errors else None,
        "error_p90_px": round(_percentile(errors, 90), 3) if errors else None,
        "bias_x_px": round(sum(dx) / len(dx), 3) if dx else None,
        "bias_y_px": round(sum(dy) / len(dy), 3) if dy else None,
    }


def _tremor_rms(points: list[tuple[float, float]]) -> float | None:
    if len(points) < 2:
        return None
    mx = median([p[0] for p in points])
    my = median([p[1] for p in points])
    return round(
        math.sqrt(sum((p[0] - mx) ** 2 + (p[1] - my) ** 2 for p in points) / len(points)),
        3,
    )


@dataclass
class _PointSamples:
    raw: list[tuple[float, float]] = field(default_factory=list)
    filtered: list[tuple[float, float]] = field(default_factory=list)
    model_unclipped: list[tuple[float, float]] = field(default_factory=list)
    yaw: list[float] = field(default_factory=list)
    pitch: list[float] = field(default_factory=list)
    scale: list[float] = field(default_factory=list)


@dataclass
class _ErrorSamples:
    errors: list[float] = field(default_factory=list)
    dx: list[float] = field(default_factory=list)
    dy: list[float] = field(default_factory=list)

    def add(self, point, target) -> None:
        dx, dy = point[0] - target[0], point[1] - target[1]
        self.errors.append(math.hypot(dx, dy))
        self.dx.append(dx)
        self.dy.append(dy)

    def report(self) -> dict:
        return _axis_stats(self.errors, self.dx, self.dy)


@dataclass
class _MetricBucket:
    raw: _ErrorSamples = field(default_factory=_ErrorSamples)
    filtered: _ErrorSamples = field(default_factory=_ErrorSamples)
    model_unclipped: _ErrorSamples = field(default_factory=_ErrorSamples)
    point_indices: set[int] = field(default_factory=set)

    def add(self, raw, filtered, target, index: int, *, model_unclipped) -> None:
        self.raw.add(raw, target)
        self.filtered.add(filtered, target)
        self.model_unclipped.add(model_unclipped, target)
        self.point_indices.add(index)

    def report(self) -> dict:
        return {
            "points": len(self.point_indices),
            "raw": self.raw.report(),
            "filtered": self.filtered.report(),
            "model_unclipped": self.model_unclipped.report(),
        }


@dataclass
class AccuracySession:
    """3s fixation per validation target with zoom/snap/Jev/click assistance off."""

    width: int
    height: int
    camera: int
    profile: CalibrationProfile
    kind: AccuracyKind = AccuracyKind.SPARSE
    smoothing: float = 1.0
    environment_memo: str = ""
    fixation_seconds: float = 3.0
    settle_seconds: float = 0.5

    def __post_init__(self):
        if not isinstance(self.kind, AccuracyKind):
            raise ValueError("지원하지 않는 정확도 측정 방식입니다.")
        if type(self.fixation_seconds) not in (int, float) or not math.isfinite(
            self.fixation_seconds
        ):
            raise ValueError("응시 시간이 유효하지 않습니다.")
        if not 2.5 <= float(self.fixation_seconds) <= 5:
            raise ValueError("응시 시간은 2.5–5초여야 합니다.")
        if type(self.settle_seconds) not in (int, float) or not 0 <= float(
            self.settle_seconds
        ) < float(self.fixation_seconds):
            raise ValueError("안정화 시간이 유효하지 않습니다.")
        if type(self.environment_memo) is not str:
            raise ValueError("환경 메모가 유효하지 않습니다.")
        if len(self.environment_memo) > 500:
            raise ValueError("환경 메모가 너무 깁니다.")
        if (
            self.profile.width != self.width
            or self.profile.height != self.height
            or self.profile.camera != self.camera
        ):
            raise ValueError("보정 프로필과 화면·카메라 설정이 일치하지 않습니다.")
        fractions = self._target_layout()
        self.targets = [(x * (self.width - 1), y * (self.height - 1)) for x, y in fractions]
        self.target_fractions = fractions
        self.target_set_id = hashlib.sha256(
            json.dumps(fractions, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        self.holdout = [pair not in _CALIBRATION_FRACTIONS for pair in fractions]
        self.index = 0
        self.started: float | None = None
        self.progress = 0.0
        self.last_timestamp: float | None = None
        self.last_clock: float | None = None
        self.assist = False
        self.point_samples = _PointSamples()
        self.point_reports: list[dict] = []
        self.sample_metrics = _MetricBucket()
        self.holdout_metrics = _MetricBucket()
        self.pose_metrics: dict[tuple[str, str, str], _MetricBucket] = {}
        self.eye_metrics = {"other_accepted": _MetricBucket(), "after_eye_closure": _MetricBucket()}
        self.post_closure_until: float | None = None
        self.recovery_from_closure = False
        self.timestamp_gaps = 0
        self.calibration_id = hashlib.sha256(
            json.dumps(asdict(self.profile), sort_keys=True, allow_nan=False).encode("utf-8")
        ).hexdigest()
        self.filters = [OneEuroFilter(self.smoothing), OneEuroFilter(self.smoothing)]
        self.blink_recovery = BlinkRecovery(stability_radius_px=25.0)
        self.eye_threshold = float(self.profile.eye_threshold)
        self.frames_total = 0
        self.frames_tracked = 0
        self.frames_excluded = 0
        self.model_rejections = 0
        self.outside_screen_samples = 0
        self.recovery_started: float | None = None
        self.recovery_durations: list[float] = []
        self.reacquisition_durations: list[float] = []
        self.completed = False
        self.aborted = False
        self.assistance = {
            "zoom": False,
            "snap": False,
            "jev": False,
            "click": False,
        }

    @property
    def sample_seconds(self) -> float:
        return float(self.fixation_seconds) - float(self.settle_seconds)

    def _target_layout(self) -> list[tuple[float, float]]:
        return validation_fractions(self.kind)

    @property
    def target_label(self) -> str:
        return f"{self.kind.label} · {self.index + 1}/{len(self.targets)}"

    @property
    def has_results(self) -> bool:
        return bool(self.point_reports or self.sample_metrics.raw.errors)

    def advance(self, now: float) -> bool:
        """Advance one displayed target at most, even without camera callbacks.

        The caller uses the same monotonic clock as observation timestamps. A
        delayed UI tick starts the next target now rather than skipping targets
        that the user never saw.
        """
        if self.completed or self.aborted:
            return self.completed
        if type(now) not in (int, float) or not math.isfinite(now) or now < 0:
            raise ValueError("정확도 측정 시각이 유효하지 않습니다.")
        if self.last_clock is not None and now < self.last_clock:
            raise ValueError("정확도 측정 시계가 이전으로 이동했습니다.")
        self.last_clock = now
        if self.started is None:
            self.started = now
        elapsed = now - self.started
        self.progress = min(1.0, max(0.0, elapsed / float(self.fixation_seconds)))
        previous = self.index
        done = self._advance_if_due(elapsed)
        if not done and self.index != previous:
            self.started = now
        return done

    def abort(self) -> None:
        self.aborted = True
        self.started = None
        self.progress = 0.0

    def feed(self, obs: FrameObservation) -> bool:
        """Return True when every validation target has been measured."""
        if self.completed or self.aborted:
            return self.completed
        if type(obs.timestamp) not in (int, float) or not math.isfinite(obs.timestamp):
            raise ValueError("정확도 측정 시각이 유효하지 않습니다.")
        self.frames_total += 1
        # A queued camera frame may belong to the previous displayed target.
        if self.started is not None and obs.timestamp < self.started:
            self.frames_excluded += 1
            return False
        if self.last_timestamp is not None and obs.timestamp <= self.last_timestamp:
            self.frames_excluded += 1
            return False
        if self.last_timestamp is not None and obs.timestamp - self.last_timestamp > 0.25:
            self.timestamp_gaps += 1
            self._reset_filters()
            self.blink_recovery.reset()
            if self.recovery_started is None:
                self.recovery_started = obs.timestamp
        self.last_timestamp = obs.timestamp
        if self.started is None:
            self.started = obs.timestamp
        elapsed = obs.timestamp - self.started
        self.progress = min(1.0, max(0.0, elapsed / float(self.fixation_seconds)))

        eyes = [
            obs.eye_open,
            *[v for v in (obs.left_eye_open, obs.right_eye_open) if v is not None],
        ]
        tracked = (
            obs.confidence >= 0.6
            and len(obs.features) == 8
            and all(math.isfinite(v) for v in obs.features)
        )
        valid = tracked and min(eyes) >= self.eye_threshold
        if not tracked:
            self._reset_filters()
        elif min(eyes) < self.eye_threshold:
            self.recovery_from_closure = True
        try:
            model_unclipped = (
                self.profile.predict_unclipped(obs.features, face_center=obs.face_center)
                if valid
                else None
            )
        except ValueError:
            self.model_rejections += 1
            self._reset_filters()
            model_unclipped = None
            valid = False
        raw = (
            bound_to_screen(model_unclipped, self.width, self.height)
            if model_unclipped is not None
            else None
        )
        gaze_ready = self.blink_recovery.update(
            obs if valid else FrameObservation(obs.timestamp, 0),
            self.eye_threshold,
            point=model_unclipped,
        )
        if self.blink_recovery.recovering:
            if self.recovery_started is None:
                self.recovery_started = obs.timestamp
            self.frames_excluded += 1
            return self._advance_if_due(elapsed)
        if self.recovery_started is not None and gaze_ready:
            duration = obs.timestamp - self.recovery_started
            self.reacquisition_durations.append(duration)
            self.recovery_started = None
            if self.recovery_from_closure:
                self.recovery_durations.append(duration)
                self.post_closure_until = obs.timestamp + 0.5
            self.recovery_from_closure = False
        if raw is None or model_unclipped is None or not gaze_ready:
            self.frames_excluded += 1
            return self._advance_if_due(elapsed)

        self.frames_tracked += 1
        sampling = float(self.settle_seconds) <= elapsed <= float(self.fixation_seconds)
        self._record_prediction(obs, raw, model_unclipped, sampling)
        return self._advance_if_due(elapsed)

    def _reset_filters(self) -> None:
        for axis in self.filters:
            axis.reset()

    def _record_prediction(self, obs, raw, model_unclipped, sampling):
        filtered = tuple(f.update(v, obs.timestamp) for f, v in zip(self.filters, raw))
        if sampling:
            self.point_samples.raw.append((float(raw[0]), float(raw[1])))
            self.point_samples.filtered.append((float(filtered[0]), float(filtered[1])))
            self.point_samples.model_unclipped.append(model_unclipped)
            self.outside_screen_samples += not (
                0 <= model_unclipped[0] <= self.width - 1
                and 0 <= model_unclipped[1] <= self.height - 1
            )
            self.point_samples.yaw.append(float(obs.features[4]))
            self.point_samples.pitch.append(float(obs.features[5]))
            self.point_samples.scale.append(float(obs.features[7]))
            target = self.targets[self.index]
            self.sample_metrics.add(
                raw, filtered, target, self.index, model_unclipped=model_unclipped
            )
            if self.holdout[self.index]:
                self.holdout_metrics.add(
                    raw, filtered, target, self.index, model_unclipped=model_unclipped
                )
            pose = (
                _yaw_bin(obs.features[4]),
                _pitch_bin(obs.features[5]),
                _distance_bin(obs.features[7]),
            )
            if pose not in self.pose_metrics:
                self.pose_metrics[pose] = _MetricBucket()
            self.pose_metrics[pose].add(
                raw, filtered, target, self.index, model_unclipped=model_unclipped
            )
            phase = (
                "after_eye_closure"
                if self.post_closure_until is not None and obs.timestamp < self.post_closure_until
                else "other_accepted"
            )
            self.eye_metrics[phase].add(
                raw, filtered, target, self.index, model_unclipped=model_unclipped
            )
        return filtered

    def _advance_if_due(self, elapsed: float) -> bool:
        if elapsed < float(self.fixation_seconds):
            return False
        self._finish_point()
        if self.index == len(self.targets):
            self.completed = True
            return True
        return False

    def _finish_point(self) -> None:
        target = self.targets[self.index]
        fraction = self.target_fractions[self.index]
        samples = self.point_samples

        def summarize(points: list[tuple[float, float]]) -> dict:
            errors = [math.hypot(p[0] - target[0], p[1] - target[1]) for p in points]
            dx = [p[0] - target[0] for p in points]
            dy = [p[1] - target[1] for p in points]
            stats = _axis_stats(errors, dx, dy)
            stats["tremor_rms_px"] = _tremor_rms(points)
            return stats

        self.point_reports.append(
            {
                "index": self.index + 1,
                "target_fraction": [round(fraction[0], 4), round(fraction[1], 4)],
                "target_px": [round(target[0], 3), round(target[1], 3)],
                "holdout_from_calibration_grid": self.holdout[self.index],
                "quality": "usable" if len(samples.raw) >= 8 else "insufficient_valid_samples",
                "raw": summarize(samples.raw),
                "filtered": summarize(samples.filtered),
                "model_unclipped": summarize(samples.model_unclipped),
                "pose_distance_bins": {
                    "yaw": _yaw_bin(median(samples.yaw)) if samples.yaw else "unknown",
                    "pitch": _pitch_bin(median(samples.pitch)) if samples.pitch else "unknown",
                    "distance": _distance_bin(median(samples.scale))
                    if samples.scale
                    else "unknown",
                },
            }
        )
        self.index += 1
        self.started = None
        self.point_samples = _PointSamples()
        self.progress = 0.0

    def _collect_bin_aggregates(self) -> list[dict]:
        return [
            {"yaw": yaw, "pitch": pitch, "distance": distance, **bucket.report()}
            for (yaw, pitch, distance), bucket in sorted(self.pose_metrics.items())
        ]

    def _overall(self, key: str) -> dict:
        errors, dx, dy, tremors = [], [], [], []
        for report in self.point_reports:
            block = report[key]
            if block["error_median_px"] is not None:
                errors.append(block["error_median_px"])
            if block["bias_x_px"] is not None:
                dx.append(block["bias_x_px"])
            if block["bias_y_px"] is not None:
                dy.append(block["bias_y_px"])
            if block["tremor_rms_px"] is not None:
                tremors.append(block["tremor_rms_px"])
        stats = _axis_stats(errors, dx, dy)
        stats["tremor_rms_median_px"] = round(median(tremors), 3) if tremors else None
        stats["points"] = len(self.point_reports)
        return stats

    def report(self) -> dict:
        total = self.frames_total
        raw = self.sample_metrics.raw.report()
        filtered = self.sample_metrics.filtered.report()
        model_unclipped = self.sample_metrics.model_unclipped.report()
        model_unclipped["points"] = len(self.sample_metrics.point_indices)
        model_unclipped["tremor_rms_median_px"] = self._overall("model_unclipped")[
            "tremor_rms_median_px"
        ]
        raw["points"] = filtered["points"] = len(self.sample_metrics.point_indices)
        raw["tremor_rms_median_px"] = self._overall("raw")["tremor_rms_median_px"]
        filtered["tremor_rms_median_px"] = self._overall("filtered")["tremor_rms_median_px"]
        usable = sum(point["quality"] == "usable" for point in self.point_reports)
        return {
            "version": 2,
            "check_kind": "gaze-accuracy-fixation",
            "date_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "environment_memo": self.environment_memo,
            "kind": self.kind.value,
            "kind_label": self.kind.label,
            "target_set_id": self.target_set_id,
            "camera": self.camera,
            "width": self.width,
            "height": self.height,
            "calibration_id": self.calibration_id,
            "smoothing": self.smoothing,
            "metric_definition": {
                "overall": "distribution_of_accepted_frame_errors",
                "raw": "screen_bounded_prediction_before_smoothing",
                "model_unclipped": "calibrated_prediction_without_screen_clamp",
                "per_target_summary": "distribution_of_target_median_errors",
                "fixation_clock": (
                    "monotonic_ui_deadlines_not_restarted_after_blinks"
                    if self.last_clock is not None
                    else "observation_timestamps_not_restarted_after_blinks"
                ),
                "distance": "apparent_face_width_ratio_not_centimeters",
                "after_eye_closure": "first_0.5s_after_recovery_including_winks",
                "blink_recovery_resume": "closure_to_recovery_including_eyes_closed_time",
                "recovery_gate": "open_90ms_and_3_predictions_pairwise_within_25px",
                "recovery_gate_coordinate_space": "calibrated_prediction_without_screen_clamp",
                "filter_recovery": FILTER_RECOVERY_POLICY,
                "quality_rule": "minimum_8_accepted_samples_per_point_not_release_acceptance",
                "holdout_reference": "all_known_builtin_grids_not_actual_training_history",
                "ground_truth": "instructed_fixation_not_independent_eye_tracking",
            },
            "fixation_seconds": float(self.fixation_seconds),
            "settle_seconds": float(self.settle_seconds),
            "assistance": dict(self.assistance),
            "complete": self.completed,
            "aborted": self.aborted,
            "planned_points": len(self.targets),
            "completed_points": len(self.point_reports),
            "usable_points": usable,
            "metrics_include_unfinished_point": bool(self.point_samples.raw),
            "measurement_valid": (
                self.completed and not self.aborted and usable == len(self.targets)
            ),
            "holdout_points": sum(
                1 for report in self.point_reports if report["holdout_from_calibration_grid"]
            ),
            "tracking": {
                "frames_total": total,
                "frames_tracked": self.frames_tracked,
                "frames_excluded": self.frames_excluded,
                "model_rejections": self.model_rejections,
                "accepted_accuracy_samples": len(self.sample_metrics.raw.errors),
                "outside_screen_samples": self.outside_screen_samples,
                "outside_screen_ratio": (
                    round(self.outside_screen_samples / len(self.sample_metrics.raw.errors), 6)
                    if self.sample_metrics.raw.errors
                    else None
                ),
                "timestamp_gaps": self.timestamp_gaps,
                "recovery_unstable_frames": self.blink_recovery.unstable_frames,
                "reacquisition_completed_count": len(self.reacquisition_durations),
                "reacquisition_in_progress": self.recovery_started is not None,
                "tracked_ratio": round(self.frames_tracked / total, 6) if total else None,
                "excluded_ratio": round(self.frames_excluded / total, 6) if total else None,
                "blink_recovery_count": len(self.recovery_durations),
                "blink_recovery_resume_median_s": (
                    round(median(self.recovery_durations), 4) if self.recovery_durations else None
                ),
                "blink_recovery_resume_p90_s": (
                    round(_percentile(self.recovery_durations, 90), 4)
                    if self.recovery_durations
                    else None
                ),
            },
            "overall_raw": raw,
            "overall_filtered": filtered,
            "overall_model_unclipped": model_unclipped,
            "per_target_summary": {
                "raw": self._overall("raw"),
                "filtered": self._overall("filtered"),
                "model_unclipped": self._overall("model_unclipped"),
            },
            "holdout_metrics": self.holdout_metrics.report(),
            "by_head_pose_distance": self._collect_bin_aggregates(),
            "by_eye_phase": {key: bucket.report() for key, bucket in self.eye_metrics.items()},
            "points": [dict(report) for report in self.point_reports],
            "stores_video": False,
            "stores_raw_features": False,
            "release_acceptance_verified": False,
        }

    def finish(self) -> dict:
        if not self.completed:
            raise ValueError("정확도 측정이 완료되지 않았습니다.")
        return self.report()


def save_accuracy_report(report: dict, path: Path) -> Path:
    path = new_report_path(path)
    if report.get("stores_video") or report.get("stores_raw_features"):
        raise ValueError("정확도 보고서는 영상·원시 특징값을 저장하지 않습니다.")
    forbidden_keys = frozenset(
        {
            "features",
            "landmarks",
            "face_landmarks",
            "video",
            "image",
            "jpeg",
            "preview",
            "raw_features",
            "frames",
        }
    )
    for key in _walk_keys(report):
        if key in forbidden_keys:
            raise ValueError("정확도 보고서는 영상·원시 특징값을 저장하지 않습니다.")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as output:
        json.dump(report, output, ensure_ascii=False, indent=2, allow_nan=False)
        output.write("\n")
    return path


def _walk_keys(value) -> list[str]:
    keys = []
    if isinstance(value, dict):
        for key, child in value.items():
            keys.append(str(key))
            keys.extend(_walk_keys(child))
    elif isinstance(value, list):
        for child in value:
            keys.extend(_walk_keys(child))
    return keys
