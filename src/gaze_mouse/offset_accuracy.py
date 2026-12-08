"""Estimate a translation on four fixations, then freeze it for a paired cursor comparison."""

from __future__ import annotations

from datetime import datetime, timezone
from math import degrees
from statistics import median

from .accuracy import (
    FILTER_RECOVERY_POLICY,
    AccuracyKind,
    AccuracySession,
    _ErrorSamples,
    _percentile,
    validation_fractions,
)
from .core import OneEuroFilter


def _angle_summary(values):
    if not values:
        return None
    return {
        "median_deg": round(degrees(median(values)), 2),
        "p10_deg": round(degrees(_percentile(values, 10)), 2),
        "p90_deg": round(degrees(_percentile(values, 90)), 2),
    }


class OffsetAccuracySession(AccuracySession):
    label = "4점 보정 효과 비교"
    anchors = ((0.14, 0.14), (0.86, 0.14), (0.86, 0.86), (0.14, 0.86))

    def _target_layout(self):
        if self.kind != AccuracyKind.SPARSE:
            raise ValueError("4점 보정 비교에는 검증점 9개가 필요합니다.")
        # Shift the middle row so even its center is independent of built-in calibration grids.
        return [
            *self.anchors,
            *((x, 0.54 if y == 0.5 else y) for x, y in validation_fractions(self.kind)),
        ]

    def __post_init__(self):
        super().__post_init__()
        self.anchor_residuals = []
        self.offset = None
        self.anchor_failed = False
        self.candidate_filters = [OneEuroFilter(self.smoothing), OneEuroFilter(self.smoothing)]
        self.baseline = _ErrorSamples()
        self.corrected = _ErrorSamples()
        self.point_corrected = _ErrorSamples()
        self.validation_points = []

    @property
    def target_label(self) -> str:
        if self.index < len(self.anchors):
            return f"기준점 {self.index + 1}/{len(self.anchors)}"
        return f"검증점 {self.index - len(self.anchors) + 1}/{self.kind.value}"

    def _reset_filters(self) -> None:
        super()._reset_filters()
        for axis in self.candidate_filters:
            axis.reset()

    def _record_prediction(self, obs, raw, model_unclipped, sampling):
        baseline = super()._record_prediction(obs, raw, model_unclipped, sampling)
        if self.offset is None:
            return baseline
        # Apply the translation before bounding either coordinate. Both filters warm up
        # on the same accepted settling frames and use the same observation timestamps.
        corrected = tuple(
            axis_filter.update(min(limit - 1, max(0.0, value + delta)), obs.timestamp)
            for value, delta, limit, axis_filter in zip(
                model_unclipped, self.offset, (self.width, self.height), self.candidate_filters
            )
        )
        if sampling:
            target = self.targets[self.index]
            self.baseline.add(baseline, target)
            self.corrected.add(corrected, target)
            self.point_corrected.add(corrected, target)
        return baseline

    def _finish_point(self):
        index = self.index
        samples = self.point_samples
        target = self.targets[index]
        super()._finish_point()
        point = self.point_reports[-1]
        if index >= len(self.anchors):
            self.validation_points.append(
                {
                    "target_fraction": point["target_fraction"],
                    "quality": point["quality"],
                    "head_yaw": _angle_summary(samples.yaw),
                    "head_pitch": _angle_summary(samples.pitch),
                    "baseline": point["filtered"],
                    "corrected": self.point_corrected.report(),
                }
            )
            self.point_corrected = _ErrorSamples()
            return
        if point["quality"] != "usable":
            self.anchor_failed = True
            return
        self.anchor_residuals.append(
            tuple(
                target[axis] - median(p[axis] for p in samples.model_unclipped) for axis in (0, 1)
            )
        )
        if len(self.anchor_residuals) == len(self.anchors):
            self.offset = tuple(median(axis) for axis in zip(*self.anchor_residuals))
            self._reset_filters()

    def _advance_if_due(self, elapsed):
        done = super()._advance_if_due(elapsed)
        if self.anchor_failed:
            self.completed = True
        return done or self.completed

    def report(self):
        usable = [p for p in self.validation_points if p["quality"] == "usable"]
        improved = sum(
            p["corrected"]["error_median_px"] < p["baseline"]["error_median_px"] for p in usable
        )
        # A frame inside this centered square measures pointing only. Several
        # consecutive frames can come from a single fixation.
        inside_target = {
            key: sum(
                -22 <= dx < 22 and -22 <= dy < 22
                for dx, dy in zip(stream.dx, stream.dy, strict=True)
            )
            for key, stream in (("baseline", self.baseline), ("corrected", self.corrected))
        }
        return {
            "version": 1,
            "check_kind": "gaze-offset-paired-fixation",
            "date_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "environment_memo": self.environment_memo,
            "calibration_id": self.calibration_id,
            "target_set_id": self.target_set_id,
            "width": self.width,
            "height": self.height,
            "camera": self.camera,
            "smoothing": self.smoothing,
            "fixation_seconds": self.fixation_seconds,
            "settle_seconds": self.settle_seconds,
            "assistance": dict(self.assistance),
            "complete": self.index == len(self.targets),
            "aborted": self.aborted,
            "anchor_failed": self.anchor_failed,
            "measurement_valid": not self.aborted
            and self.offset is not None
            and len(usable) == self.kind.value,
            "anchor_points": [
                {
                    "target_fraction": p["target_fraction"],
                    "quality": p["quality"],
                    "sample_count": p["raw"]["sample_count"],
                }
                for p in self.point_reports[: len(self.anchors)]
            ],
            "offset_px": self.offset,
            "metric_definition": "same_accepted_validation_frames_after_screen_clamp_and_smoothing",
            "filter_recovery": FILTER_RECOVERY_POLICY,
            "recovery_gate_coordinate_space": "calibrated_prediction_without_screen_clamp",
            "paired_frames": len(self.baseline.errors),
            "frames_inside_centered_44px_square": inside_target,
            "tracking": {
                "frames_total": self.frames_total,
                "frames_excluded": self.frames_excluded,
                "model_rejections": self.model_rejections,
            },
            "metrics_include_unfinished_validation_point": bool(self.point_corrected.errors),
            "usable_validation_points": len(usable),
            "improved_validation_points": improved,
            "baseline": self.baseline.report(),
            "corrected": self.corrected.report(),
            "validation_points": list(self.validation_points),
            "stores_video": False,
            "stores_raw_features": False,
            "release_acceptance_verified": False,
        }
