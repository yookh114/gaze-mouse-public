"""Saved regression cases. Do not run while the user's test hold remains active."""

from copy import deepcopy

import pytest

from gaze_mouse.accuracy import AccuracySession
from gaze_mouse.accuracy_compare import compare_accuracy_reports, read_accuracy_report
from gaze_mouse.calibration import CalibrationProfile
from gaze_mouse.core import FrameObservation


def _completed_report(*, yaw=0.0, face_scale=0.14):
    profile = CalibrationProfile(
        camera=0,
        width=1920,
        height=1080,
        mean=[0, 0],
        scale=[1, 1],
        coefficients=[[960, 540], [400, 0], [0, 300], [0, 0], [0, 0], [0, 0]],
        correction=[[0, 0], [0, 0], [0, 0]],
        degree=2,
    )
    session = AccuracySession(1920, 1080, 0, profile)
    session.advance(10)
    for index in range(9):
        start = 10 + index * 3
        for step in range(90):
            features = (0.0,) * 4 + (yaw, 0.0, 0.0, face_scale)
            session.feed(FrameObservation(start + step / 30, 1, features, 0.3))
        session.advance(start + 3)
    return session.finish()


def test_matching_reports_compare_descriptively_without_exporting_environment_memo():
    before = _completed_report()
    after = deepcopy(before)
    after["environment_memo"] = "private room details"
    after["smoothing"] = 1.5
    after["calibration_id"] = "b" * 64
    after["tracking"]["excluded_ratio"] = min(1, before["tracking"]["excluded_ratio"] + 0.1)
    result = compare_accuracy_reports(before, after)
    assert result["filtered"]["after_minus_before_px"] == {
        "error_median_px": 0.0,
        "error_p90_px": 0.0,
    }
    assert not result["statistical_significance_assessed"]
    assert not result["release_acceptance_verified"]
    assert result["by_eye_phase"]["after_eye_closure"]["raw"] == {
        "before": {"sample_count": 0, "error_median_px": None, "error_p90_px": None},
        "after": {"sample_count": 0, "error_median_px": None, "error_p90_px": None},
        "after_minus_before_px": {"error_median_px": None, "error_p90_px": None},
    }
    assert "private room details" not in str(result)
    assert any("제외 비율이 증가" in warning for warning in result["warnings"])


def test_filter_reset_policy_is_part_of_the_measurement_conditions():
    current = _completed_report()
    legacy = deepcopy(current)
    del legacy["metric_definition"]["filter_recovery"]
    with pytest.raises(ValueError, match="metric_definition"):
        compare_accuracy_reports(legacy, current)
    assert (
        compare_accuracy_reports(legacy, legacy)["filtered"]["after_minus_before_px"][
            "error_median_px"
        ]
        == 0
    )


@pytest.mark.parametrize(
    "key,value",
    [
        ("width", 1280),
        ("camera", 1),
        ("fixation_seconds", 4),
        ("target_set_id", "b" * 64),
        ("version", 1),
        ("measurement_valid", False),
        ("aborted", True),
        ("metrics_include_unfinished_point", True),
    ],
)
def test_mismatched_or_unfinished_measurements_are_rejected(key, value):
    before = _completed_report()
    after = deepcopy(before)
    after[key] = value
    with pytest.raises(ValueError):
        compare_accuracy_reports(before, after)


def test_actual_target_positions_are_compared_even_when_identifier_matches():
    before = _completed_report()
    after = deepcopy(before)
    after["points"][0]["target_px"][0] += 1
    with pytest.raises(ValueError, match="실제 측정점"):
        compare_accuracy_reports(before, after)


def test_observation_clock_and_ui_deadlines_cannot_be_mixed():
    before = _completed_report()
    after = deepcopy(before)
    after["metric_definition"]["fixation_clock"] = (
        "observation_timestamps_not_restarted_after_blinks"
    )
    with pytest.raises(ValueError, match="metric_definition"):
        compare_accuracy_reports(before, after)


def test_nonfinite_error_statistics_are_rejected():
    before = _completed_report()
    after = deepcopy(before)
    after["overall_raw"]["error_p90_px"] = float("nan")
    with pytest.raises(ValueError, match="오차 값"):
        compare_accuracy_reports(before, after)


def test_large_or_non_object_reports_are_rejected(tmp_path):
    path = tmp_path / "large.json"
    path.write_bytes(b" " * (2 * 1024 * 1024 + 1))
    with pytest.raises(ValueError, match="2MB"):
        read_accuracy_report(path)
    path.write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="JSON 객체"):
        read_accuracy_report(path)


def test_unclipped_error_channel_is_compared_and_required_when_declared():
    before = _completed_report()
    result = compare_accuracy_reports(before, deepcopy(before))
    assert result["model_unclipped"]["after_minus_before_px"] == {
        "error_median_px": 0.0,
        "error_p90_px": 0.0,
    }
    assert result["outside_screen_ratio"] == {"before": 0.0, "after": 0.0}
    after = deepcopy(before)
    del after["overall_model_unclipped"]
    with pytest.raises(ValueError, match="오차 통계"):
        compare_accuracy_reports(before, after)


def test_legacy_reports_compare_without_inventing_unclipped_model_metrics():
    before = _completed_report()
    del before["metric_definition"]["model_unclipped"]
    del before["metric_definition"]["raw"]
    del before["overall_model_unclipped"]
    result = compare_accuracy_reports(before, deepcopy(before))
    assert result["model_unclipped"] is None
    assert any("모델 오차가 없습니다" in warning for warning in result["warnings"])


def test_inconsistent_outside_screen_ratio_is_rejected():
    before = _completed_report()
    after = deepcopy(before)
    after["tracking"]["outside_screen_ratio"] = 0.5
    with pytest.raises(ValueError, match="화면 밖 예측 비율"):
        compare_accuracy_reports(before, after)


def test_pose_comparison_pairs_matching_buckets_and_keeps_missing_deltas_empty():
    before = _completed_report(yaw=-0.3)
    result = compare_accuracy_reports(before, deepcopy(before))
    original_bucket = before["by_head_pose_distance"][0]
    matched = result["by_head_pose_distance"][0]
    assert (matched["yaw"], matched["pitch"], matched["distance"]) == ("left", "center", "mid")
    assert (
        matched["filtered"]["before"]["sample_count"] == original_bucket["filtered"]["sample_count"]
    )
    assert matched["filtered"]["after_minus_before_px"] == {
        "error_median_px": 0.0,
        "error_p90_px": 0.0,
    }

    after = _completed_report(yaw=0.3, face_scale=0.18)
    result = compare_accuracy_reports(before, after)
    left, right = result["by_head_pose_distance"]
    assert [(row["yaw"], row["distance"]) for row in (left, right)] == [
        ("left", "mid"),
        ("right", "near"),
    ]
    assert left["raw"]["after"]["sample_count"] == right["raw"]["before"]["sample_count"] == 0
    assert (
        left["raw"]["after_minus_before_px"]
        == right["raw"]["after_minus_before_px"]
        == {
            "error_median_px": None,
            "error_p90_px": None,
        }
    )
    assert any("한쪽에만" in warning for warning in result["warnings"])


def test_older_report_can_still_be_compared_when_pose_data_is_missing():
    before = _completed_report()
    after = deepcopy(before)
    del before["by_head_pose_distance"]
    result = compare_accuracy_reports(before, after)
    assert result["by_head_pose_distance"] is None
    assert result["filtered"]["after_minus_before_px"]["error_median_px"] == 0


@pytest.mark.parametrize("damage", ["invalid_label", "duplicate", "count"])
def test_pose_comparison_rejects_invalid_buckets(damage):
    before = _completed_report()
    after = deepcopy(before)
    bins = after["by_head_pose_distance"]
    if damage == "invalid_label":
        bins[0]["yaw"] = "unexpected"
    elif damage == "duplicate":
        bins.append(deepcopy(bins[0]))
    else:
        for channel in ("raw", "filtered", "model_unclipped"):
            bins[0][channel]["sample_count"] -= 1
    with pytest.raises(ValueError, match="머리 자세·거리 구간"):
        compare_accuracy_reports(before, after)
