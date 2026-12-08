"""Compare complete local gaze target trials on the same exact-size layout."""

import argparse
import json
from pathlib import Path
from statistics import median

from .benchmark import (
    CLICK_ATTRIBUTION,
    NATIVE_PIXEL_MEASUREMENT,
    QT_GEOMETRY_MEASUREMENT,
    BenchmarkSource,
    TargetingMethod,
)
from .core import ClickPath


def _read(path: Path) -> dict:
    path = path.absolute()
    if any(part.is_symlink() or part.is_junction() for part in (path, *path.parents)):
        raise ValueError("연결 경로의 시험 보고서는 읽지 않습니다.")
    with path.open("rb") as source:
        data = source.read(1_000_001)
    if len(data) > 1_000_000:
        raise ValueError("표적 시험 보고서의 크기가 1MB를 넘습니다.")
    report = json.loads(data)
    if not isinstance(report, dict):
        raise ValueError("표적 시험 보고서는 JSON 객체여야 합니다.")
    return report


def _identity(value: object) -> bool:
    return (
        isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)
    )


def _validate(
    report: dict, method: TargetingMethod
) -> tuple[str, str, float, int, str, int | None]:
    if (
        type(report.get("version")) is not int
        or report["version"] != 1
        or report.get("check_kind") != "local-target-selection"
        or report.get("method_declared") != method.value
        or report.get("input_source_declared") != BenchmarkSource.GAZE_DECLARED.value
        or report.get("complete") is not True
        or report.get("aborted") is not False
        or report.get("layout_changed") is not False
        or report.get("selection_timing") != "target_ui_ready_to_first_release_timeout_at_10s"
    ):
        raise ValueError(f"{method.value}의 완료된 시선 표적 시험 보고서가 필요합니다.")

    layout = report.get("layout")
    if not isinstance(layout, dict) or not _identity(layout.get("id")):
        raise ValueError("표적 배치 정보가 없습니다.")
    ratio, sizes = layout.get("device_pixel_ratio"), layout.get("observed_sizes_px")
    measurement, native_dpi = layout.get("measurement"), layout.get("windows_dpi")
    if (
        layout.get("nominal_size_px") != 44
        or layout.get("size_44px_exact") is not True
        or measurement not in (QT_GEOMETRY_MEASUREMENT, NATIVE_PIXEL_MEASUREMENT)
        or (
            measurement == NATIVE_PIXEL_MEASUREMENT
            and (ratio != 1 or type(native_dpi) is not int or native_dpi <= 0)
        )
        or (measurement == QT_GEOMETRY_MEASUREMENT and native_dpi is not None)
        or type(ratio) not in (int, float)
        or not 0.5 <= ratio <= 8
        or not isinstance(sizes, list)
        or len(sizes) != 9
        or any(
            not isinstance(size, list)
            or len(size) != 2
            or any(type(px) not in (int, float) or not 43.99 < px < 44.01 for px in size)
            for size in sizes
        )
    ):
        raise ValueError("44×44px로 계산된 표적 배치만 비교합니다. 화면 배율과 크기를 확인하세요.")
    target_set = report.get("target_set_id")
    trials = report.get("trials")
    if (
        not _identity(target_set)
        or not isinstance(trials, list)
        or len(trials) not in range(9, 271, 9)
        or any(
            type(report.get(key)) is not int or report[key] != len(trials)
            for key in ("planned_trials", "completed_trials")
        )
    ):
        raise ValueError("표적 순서 또는 시행 수가 유효하지 않습니다.")
    attribution = report.get("click_attribution")
    if attribution not in (None, CLICK_ATTRIBUTION):
        raise ValueError("알 수 없는 클릭 경로 기록 방식입니다.")
    for index, trial in enumerate(trials, 1):
        if (
            not isinstance(trial, dict)
            or type(trial.get("trial")) is not int
            or trial["trial"] != index
            or trial.get("outcome") not in ("correct", "miss", "timeout")
            or trial.get("input_kind") not in ("pointer", "none")
            or type(trial.get("elapsed_ms")) not in (int, float)
            or not 0 <= trial["elapsed_ms"] <= 10_000
            or (trial["outcome"] == "timeout" and trial["elapsed_ms"] != 10_000)
            or (trial["outcome"] != "timeout" and trial["input_kind"] != "pointer")
        ):
            raise ValueError("시행 순서·결과·입력 또는 시간이 유효하지 않습니다.")
        if attribution is None:
            if "received_click_path" in trial:
                raise ValueError("클릭 경로의 기록 방식이 없습니다.")
        else:
            path = trial.get("received_click_path")
            if "received_click_path" not in trial or (
                path is not None
                and (
                    path not in tuple(ClickPath)
                    or trial["input_kind"] != "pointer"
                    or trial["outcome"] == "timeout"
                )
            ):
                raise ValueError("시행의 클릭 경로 기록이 유효하지 않습니다.")
    return target_set, layout["id"], ratio, len(trials), measurement, native_dpi


def compare_target_reports(direct: dict, magnify: dict, semantic: dict) -> dict:
    reports = (direct, magnify, semantic)
    identities = [
        _validate(report, method) for method, report in zip(TargetingMethod, reports, strict=True)
    ]
    target_set, layout_id, ratio, count, measurement, native_dpi = identities[0]
    if any(identity != identities[0] for identity in identities[1:]):
        raise ValueError("세 방식의 표적 순서·배치·배율·시행 수가 일치해야 합니다.")
    hit_test = direct.get("selection_hit_test")
    if any(report.get("selection_hit_test") != hit_test for report in reports[1:]):
        raise ValueError("세 방식의 표적 위치 판정 규칙이 일치해야 합니다.")

    summaries = {}
    for method, report in zip(TargetingMethod, reports, strict=True):
        trials = report["trials"]
        correct = sum(trial["outcome"] == "correct" for trial in trials)
        miss = sum(trial["outcome"] == "miss" for trial in trials)
        summaries[method.value] = {
            "correct": correct,
            "misses": miss,
            "timeouts": count - correct - miss,
            "success_rate": correct / count,
            "observed_90_percent_success": 10 * correct >= 9 * count,
            "miss_rate": miss / count,
            "all_trials_median_ms": median(trial["elapsed_ms"] for trial in trials),
        }
    paired_misses = [
        (a["outcome"] == "miss", b["outcome"] == "miss")
        for a, b in zip(magnify["trials"], semantic["trials"], strict=True)
    ]
    return {
        "version": 1,
        "check_kind": "matched-local-gaze-target-comparison",
        "target_set_id": target_set,
        "layout_id": layout_id,
        "device_pixel_ratio": ratio,
        "layout_measurement": measurement,
        "windows_dpi": native_dpi,
        "trials_per_method": count,
        "timing_scope": "all_trials_ui_ready_to_first_release_with_timeouts",
        "selection_hit_test": hit_test,
        "methods": summaries,
        "semantic_vs_magnify": {
            "semantic_only_misses": paired_misses.count((False, True)),
            "magnify_only_misses": paired_misses.count((True, False)),
            "miss_rate_difference": (
                summaries["semantic"]["misses"] - summaries["magnify"]["misses"]
            )
            / count,
        },
        "physical_size_independently_verified": False,
        "source_or_jev_use_independently_verified": False,
        "statistical_significance_assessed": False,
        "release_acceptance_verified": False,
        **(
            {"semantic_received_jev_releases": _summarize_jev_receipts(semantic["trials"])}
            if semantic.get("click_attribution") == CLICK_ATTRIBUTION
            else {}
        ),
    }


def _summarize_jev_receipts(trials: list[dict]) -> dict:
    marked = [trial for trial in trials if trial["received_click_path"] == ClickPath.JEV]
    return {
        "trials": len(marked),
        "correct": sum(trial["outcome"] == "correct" for trial in marked),
        "median_ms": median(trial["elapsed_ms"] for trial in marked) if marked else None,
        "completed_pointer_trials_without_a_matching_tag": sum(
            trial["outcome"] != "timeout" and trial["received_click_path"] is None
            for trial in trials
        ),
        "scope": "matching_release_tags_only_jev_jobs_without_a_received_release_are_unattributed",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for method in TargetingMethod:
        parser.add_argument(method.value, type=Path)
    args = parser.parse_args()
    try:
        result = compare_target_reports(
            _read(args.direct), _read(args.magnify), _read(args.semantic)
        )
        print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    except (OSError, ValueError, RecursionError) as exc:
        parser.exit(2, f"비교 중단: {exc}\n")


if __name__ == "__main__":
    main()
