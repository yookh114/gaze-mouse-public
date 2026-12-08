"""Offline, descriptive comparison of matching local fixation reports."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

from .benchmark import new_report_path

POSE_LABELS = {
    "yaw": ("left", "center", "right"),
    "pitch": ("up", "center", "down"),
    "distance": ("near", "mid", "far"),
}
EMPTY_METRIC = {"sample_count": 0, "error_median_px": None, "error_p90_px": None}


def read_accuracy_report(path: Path) -> dict:
    path = path.absolute()
    if any(p.is_symlink() or p.is_junction() for p in (path, *path.parents)):
        raise ValueError("연결 경로의 보고서는 읽지 않습니다.")
    with path.open("rb") as source:
        data = source.read(2 * 1024 * 1024 + 1)
    if len(data) > 2 * 1024 * 1024:
        raise ValueError("정확도 보고서는 2MB 이하여야 합니다.")
    try:
        report = json.loads(data)
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise ValueError("정확도 보고서 JSON이 유효하지 않습니다.") from exc
    if not isinstance(report, dict):
        raise ValueError("정확도 보고서는 JSON 객체여야 합니다.")
    return report


def _metric(block: object) -> dict:
    if not isinstance(block, dict):
        raise ValueError("오차 통계가 없습니다.")
    count = block.get("sample_count")
    if type(count) is not int or count < 0:
        raise ValueError("표본 수가 유효하지 않습니다.")
    result = {"sample_count": count}
    for name in ("error_median_px", "error_p90_px"):
        value = block.get(name)
        if count == 0:
            if value is not None:
                raise ValueError("표본 없는 오차 통계는 비어 있어야 합니다.")
        elif type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            raise ValueError("오차 값이 유효하지 않습니다.")
        result[name] = value
    if count and result["error_median_px"] > result["error_p90_px"]:
        raise ValueError("오차 중앙값이 P90보다 큽니다.")
    return result


def _validate(report: dict) -> tuple[str, ...]:
    if (
        report.get("version") != 2
        or report.get("check_kind") != "gaze-accuracy-fixation"
        or report.get("complete") is not True
        or report.get("aborted") is not False
        or report.get("measurement_valid") is not True
        or report.get("metrics_include_unfinished_point") is not False
        or report.get("stores_video") is not False
        or report.get("stores_raw_features") is not False
        or report.get("assistance") != {"zoom": False, "snap": False, "jev": False, "click": False}
    ):
        raise ValueError("완료되고 표본 조건을 충족한 버전 2 측정 보고서만 비교합니다.")
    definition = report.get("metric_definition")
    if not isinstance(definition, dict) or definition.get("overall") != (
        "distribution_of_accepted_frame_errors"
    ):
        raise ValueError("채택 프레임 오차 분포 보고서가 아닙니다.")
    if definition.get("fixation_clock") not in (
        "monotonic_ui_deadlines_not_restarted_after_blinks",
        "observation_timestamps_not_restarted_after_blinks",
    ):
        raise ValueError("지원하지 않는 측정 시계입니다.")
    model_definition = definition.get("model_unclipped")
    if model_definition not in (None, "calibrated_prediction_without_screen_clamp"):
        raise ValueError("지원하지 않는 모델 오차 정의입니다.")
    channels = ("raw", "filtered") + (("model_unclipped",) if model_definition else ())
    for key in ("calibration_id", "target_set_id"):
        value = report.get(key)
        if (
            not isinstance(value, str)
            or len(value) != 64
            or any(c not in "0123456789abcdef" for c in value)
        ):
            raise ValueError("보정·측정점 식별자가 유효하지 않습니다.")
    count = report.get("kind")
    points = report.get("points")
    if (
        type(count) is not int
        or count not in (9, 16, 25)
        or not isinstance(points, list)
        or len(points) != count
        or any(
            type(report.get(key)) is not int or report[key] != count
            for key in ("planned_points", "completed_points", "usable_points")
        )
    ):
        raise ValueError("측정점이 누락되었거나 지원하지 않는 배치입니다.")
    for key in ("width", "height", "camera"):
        value = report.get(key)
        if type(value) is not int or value < (0 if key == "camera" else 1):
            raise ValueError("화면·카메라 설정이 유효하지 않습니다.")
    for key in ("fixation_seconds", "settle_seconds", "smoothing"):
        value = report.get(key)
        if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
            raise ValueError("측정 시간·필터 설정이 유효하지 않습니다.")
    if not 0 <= report["settle_seconds"] < report["fixation_seconds"]:
        raise ValueError("측정 시간 설정이 유효하지 않습니다.")
    for index, point in enumerate(points, 1):
        if (
            not isinstance(point, dict)
            or type(point.get("index")) is not int
            or point["index"] != index
            or point.get("quality") != "usable"
            or type(point.get("holdout_from_calibration_grid")) is not bool
        ):
            raise ValueError("측정점 순서·표본 조건이 유효하지 않습니다.")
        for key in ("target_fraction", "target_px"):
            pair = point.get(key)
            if (
                not isinstance(pair, list)
                or len(pair) != 2
                or any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in pair)
            ):
                raise ValueError("측정점 위치가 유효하지 않습니다.")
        for channel in channels:
            if _metric(point.get(channel))["sample_count"] < 8:
                raise ValueError("측정점의 표본 수가 부족합니다.")
        if len({point[channel]["sample_count"] for channel in channels}) != 1:
            raise ValueError("측정점의 오차 채널별 표본 수가 다릅니다.")
    for channel in channels:
        overall = _metric(report.get(f"overall_{channel}"))
        if overall["sample_count"] != sum(p[channel]["sample_count"] for p in points):
            raise ValueError("전체 표본 수와 측정점 표본 수가 다릅니다.")
    holdout = report.get("holdout_metrics")
    phases = report.get("by_eye_phase")
    if not isinstance(holdout, dict) or not isinstance(phases, dict):
        raise ValueError("검증점·눈감음 구간 통계가 없습니다.")
    for channel in channels:
        if _metric(holdout.get(channel))["sample_count"] != sum(
            p[channel]["sample_count"] for p in points if p["holdout_from_calibration_grid"]
        ):
            raise ValueError("검증점 표본 수가 다릅니다.")
        phase_count = 0
        for key in ("other_accepted", "after_eye_closure"):
            bucket = phases.get(key)
            if not isinstance(bucket, dict):
                raise ValueError("눈감음 구간 통계가 없습니다.")
            phase_count += _metric(bucket.get(channel))["sample_count"]
        if phase_count != report[f"overall_{channel}"]["sample_count"]:
            raise ValueError("눈감음 구간별 표본 수가 전체와 다릅니다.")
    tracking = report.get("tracking")
    if not isinstance(tracking, dict):
        raise ValueError("추적 제외 통계가 없습니다.")
    ratio = tracking.get("excluded_ratio")
    if type(ratio) not in (int, float) or not math.isfinite(ratio) or not 0 <= ratio <= 1:
        raise ValueError("추적 제외 비율이 유효하지 않습니다.")
    if model_definition:
        outside = tracking.get("outside_screen_samples")
        ratio = tracking.get("outside_screen_ratio")
        total = report["overall_model_unclipped"]["sample_count"]
        if (
            type(outside) is not int
            or not 0 <= outside <= total
            or type(ratio) not in (int, float)
            or not math.isfinite(ratio)
            or abs(ratio - outside / total) > 0.000001
        ):
            raise ValueError("화면 밖 예측 비율이 유효하지 않습니다.")
    return channels


def _delta(before: dict, after: dict) -> dict:
    first, second = _metric(before), _metric(after)
    return {
        "before": first,
        "after": second,
        "after_minus_before_px": {
            key: round(second[key] - first[key], 3)
            if first[key] is not None and second[key] is not None
            else None
            for key in ("error_median_px", "error_p90_px")
        },
    }


def _pose_buckets(report: dict, channels: tuple[str, ...]) -> dict | None:
    if "by_head_pose_distance" not in report:
        return None  # Earlier reports may omit this optional breakdown.
    bins = report["by_head_pose_distance"]
    if not isinstance(bins, list):
        raise ValueError("머리 자세·거리 구간 형식이 유효하지 않습니다.")
    indexed = {}
    for bucket in bins:
        if not isinstance(bucket, dict) or any(
            bucket.get(axis) not in labels for axis, labels in POSE_LABELS.items()
        ):
            raise ValueError("머리 자세·거리 구간 이름이 유효하지 않습니다.")
        key = tuple(bucket[axis] for axis in POSE_LABELS)
        if key in indexed:
            raise ValueError("머리 자세·거리 구간이 중복되었습니다.")
        metrics = {channel: _metric(bucket.get(channel)) for channel in channels}
        count = metrics["raw"]["sample_count"]
        if count == 0 or any(metric["sample_count"] != count for metric in metrics.values()):
            raise ValueError("머리 자세·거리 구간의 표본 수가 유효하지 않습니다.")
        indexed[key] = metrics
    if (
        sum(metrics["raw"]["sample_count"] for metrics in indexed.values())
        != report["overall_raw"]["sample_count"]
    ):
        raise ValueError("머리 자세·거리 구간의 표본 수 합계가 전체와 다릅니다.")
    return indexed


def compare_accuracy_reports(before: dict, after: dict) -> dict:
    channels = _validate(before)
    _validate(after)
    conditions = (
        "width",
        "height",
        "camera",
        "kind",
        "target_set_id",
        "fixation_seconds",
        "settle_seconds",
        "metric_definition",
        "assistance",
    )
    for key in conditions:
        if before.get(key) != after.get(key) or before.get(key) is None:
            raise ValueError(f"측정 조건이 다르거나 없습니다: {key}")
    layout_keys = ("target_fraction", "target_px", "holdout_from_calibration_grid")
    for first, second in zip(before["points"], after["points"]):
        if any(first.get(key) != second.get(key) for key in layout_keys):
            raise ValueError("실제 측정점 위치·검증점 구분이 다릅니다.")
    warnings = [
        "연속 프레임은 독립적인 시행이 아닙니다. 통계적 유의성·출시 합격을 판정하지 않습니다.",
        "지시한 점을 바라봤다는 전제의 오차입니다. 별도 센서로 참 시선을 확인하지 않았습니다.",
    ]
    for key in ("calibration_id", "smoothing", "environment_memo"):
        if before.get(key) != after.get(key):
            warnings.append(f"{key} 변경: 다른 조건의 영향이 포함될 수 있습니다.")
    if after["tracking"]["excluded_ratio"] > before["tracking"]["excluded_ratio"]:
        warnings.append("추적 제외 비율이 증가했습니다. 낮은 오차만으로 개선을 판단하지 마세요.")
    if "model_unclipped" not in channels:
        warnings.append("이 보고서에는 화면 경계 제한 전의 모델 오차가 없습니다.")
    before_pose = _pose_buckets(before, channels)
    after_pose = _pose_buckets(after, channels)
    pose_comparison = None
    if before_pose is not None and after_pose is not None:
        if before_pose.keys() != after_pose.keys():
            warnings.append("일부 머리 자세·거리 구간은 측정 한쪽에만 표본이 있습니다.")
        pose_comparison = [
            {
                **dict(zip(POSE_LABELS, key, strict=True)),
                **{
                    channel: _delta(
                        before_pose.get(key, {}).get(channel, EMPTY_METRIC),
                        after_pose.get(key, {}).get(channel, EMPTY_METRIC),
                    )
                    for channel in channels
                },
            }
            for key in sorted(before_pose.keys() | after_pose.keys())
        ]
    else:
        warnings.append(
            "두 보고서에 머리 자세·거리 통계가 있어야 구간별 오차를 비교할 수 있습니다."
        )
    return {
        "version": 1,
        "check_kind": "gaze-accuracy-comparison",
        "conditions": {key: before[key] for key in conditions if key != "metric_definition"},
        "metric_definition": {
            "overall": before["metric_definition"]["overall"],
            "fixation_clock": before["metric_definition"]["fixation_clock"],
            "model_unclipped": before["metric_definition"].get("model_unclipped"),
        },
        "raw": _delta(before["overall_raw"], after["overall_raw"]),
        "filtered": _delta(before["overall_filtered"], after["overall_filtered"]),
        "model_unclipped": (
            _delta(before["overall_model_unclipped"], after["overall_model_unclipped"])
            if "model_unclipped" in channels
            else None
        ),
        "holdout": {
            channel: _delta(before["holdout_metrics"][channel], after["holdout_metrics"][channel])
            for channel in channels
        },
        "by_eye_phase": {
            phase: {
                channel: _delta(
                    before["by_eye_phase"][phase][channel], after["by_eye_phase"][phase][channel]
                )
                for channel in channels
            }
            for phase in ("other_accepted", "after_eye_closure")
        },
        "by_head_pose_distance": pose_comparison,
        "excluded_ratio": {
            "before": before["tracking"]["excluded_ratio"],
            "after": after["tracking"]["excluded_ratio"],
        },
        "outside_screen_ratio": {
            "before": before["tracking"].get("outside_screen_ratio"),
            "after": after["tracking"].get("outside_screen_ratio"),
        },
        "warnings": warnings,
        "statistical_significance_assessed": False,
        "release_acceptance_verified": False,
        "stores_video": False,
        "stores_raw_features": False,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="같은 조건의 로컬 정확도 보고서 전후 비교")
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        result = compare_accuracy_reports(
            read_accuracy_report(args.before), read_accuracy_report(args.after)
        )
        text = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        if args.output is not None:
            output = new_report_path(args.output)
            output.parent.mkdir(parents=True, exist_ok=True)
            with output.open("x", encoding="utf-8") as destination:
                destination.write(text)
        else:
            print(text, end="")
    except (OSError, ValueError) as exc:
        parser.exit(2, f"비교 중단: {exc}\n")


if __name__ == "__main__":
    main()
