"""Accuracy measurement aggregates only; no video or raw feature persistence."""

from __future__ import annotations

import json
from copy import deepcopy
from dataclasses import asdict

import pytest

from gaze_mouse.accuracy import (
    AccuracyKind,
    AccuracySession,
    save_accuracy_report,
    validation_fractions,
)
from gaze_mouse.calibration import CalibrationProfile
from gaze_mouse.core import FrameObservation
from gaze_mouse.offset_accuracy import OffsetAccuracySession
from gaze_mouse.session import CalibrationKind, CalibrationSession


def _profile(width=1920, height=1080, camera=0) -> CalibrationProfile:
    return CalibrationProfile(
        camera=camera,
        width=width,
        height=height,
        mean=[0, 0],
        scale=[1, 1],
        coefficients=[[960, 540], [400, 0], [0, 300], [0, 0], [0, 0], [0, 0]],
        correction=[[0, 0], [0, 0], [0, 0]],
        degree=2,
    )


def _features(offset=0.0, yaw=0.0, pitch=0.0, scale=0.14):
    return (offset, offset, offset, offset, yaw, pitch, 0.0, scale)


@pytest.mark.parametrize("validation_bias", [120, 0])
def test_offset_is_frozen_and_scored_on_same_separate_fixations(
    validation_bias, monkeypatch, tmp_path
):
    profile = _profile()
    original = deepcopy(asdict(profile))
    monkeypatch.setattr(CalibrationProfile, "predict_unclipped", lambda self, f, **kw: (f[0], f[1]))
    session = OffsetAccuracySession(1920, 1080, 0, profile)
    assert len(set(session.targets)) == 13
    assert all(session.holdout[4:])
    for index, (x, y) in enumerate(session.targets):
        start = 10.0 + index * 3
        session.advance(start)
        bias = 120 if index < 4 else validation_bias
        for step in range(90):
            # Lose tracking on one validation target during otherwise usable frames.
            confidence = 0 if index == 5 and 40 <= step < 50 else 1
            yaw = -0.1 if step < 52 else 0.1
            session.feed(
                FrameObservation(
                    start + step / 30, confidence, (x + bias, y, 0, 0, yaw, -0.04, 0, 0.14), 0.3
                )
            )
        session.advance(start + 3)
    report = session.finish()
    assert report["measurement_valid"]
    assert report["improved_validation_points"] == (9 if validation_bias else 0)
    inside = report["frames_inside_centered_44px_square"]
    accurate, displaced = (
        ("corrected", "baseline") if validation_bias else ("baseline", "corrected")
    )
    assert inside[accurate] == report["paired_frames"] and inside[displaced] == 0
    assert report["offset_px"] == pytest.approx((-120, 0))
    assert len(report["anchor_points"]) == 4 and len(report["validation_points"]) == 9
    counts = [p["baseline"]["sample_count"] for p in report["validation_points"]]
    angle = report["validation_points"][0]["head_yaw"]
    assert (angle["p10_deg"], angle["p90_deg"]) == (-5.73, 5.73)
    assert report["validation_points"][0]["head_pitch"]["median_deg"] == -2.29
    assert 0 < counts[1] < counts[0]
    assert counts == [p["corrected"]["sample_count"] for p in report["validation_points"]]
    assert (
        sum(counts)
        == report["paired_frames"]
        == report["corrected"]["sample_count"]
        == report["baseline"]["sample_count"]
    )
    assert report["baseline"]["error_median_px"] == pytest.approx(validation_bias, abs=1)
    assert report["corrected"]["error_median_px"] == pytest.approx(120 - validation_bias, abs=1)
    assert asdict(profile) == original
    dest = save_accuracy_report(report, tmp_path / "paired.json")
    assert json.loads(dest.read_text(encoding="utf-8"))["release_acceptance_verified"] is False


def test_offset_diagnostic_stops_on_unusable_anchor():
    session = OffsetAccuracySession(1920, 1080, 0, _profile())
    session.advance(10)
    assert session.advance(13)
    report = session.finish()
    assert report["anchor_failed"] and not report["measurement_valid"] and not report["complete"]
    assert report["paired_frames"] == 0 and report["offset_px"] is None
    assert report["usable_validation_points"] == report["improved_validation_points"] == 0
    assert report["frames_inside_centered_44px_square"] == {"baseline": 0, "corrected": 0}


def test_fixation_counts_only_stable_unclipped_samples_after_reopening(monkeypatch):
    session = AccuracySession(1920, 1080, 0, _profile(), settle_seconds=0)
    monkeypatch.setattr(CalibrationProfile, "predict_unclipped", lambda self, f, **kw: f[:2])
    for t, x, eye in [
        (10, 100, 0.3),
        (10.04, -10, 0.04),
        (10.08, -100, 0.3),
        (10.12, -250, 0.3),
        (10.16, -130, 0.3),
        (10.20, -300, 0.3),
    ]:
        session.feed(FrameObservation(t, 1, (x, x) + (0.0,) * 6, eye))
    assert session.point_samples.raw == [(100, 100)]
    for t, x in [(10.24, -303), (10.28, -305)]:
        session.feed(FrameObservation(t, 1, (x, x) + (0.0,) * 6, 0.3))
    assert session.point_samples.raw == [(100, 100), (0, 0)]
    assert session.point_samples.model_unclipped[-1] == (-305, -305)


@pytest.mark.parametrize("interruption", ["tracking_loss", "camera_gap", "pose_rejection", "blink"])
def test_paired_filters_reacquire_like_the_live_pointer(monkeypatch, interruption):
    session = OffsetAccuracySession(1920, 1080, 0, _profile(), settle_seconds=0)

    def predict(self, features, **kwargs):
        if features[7] < 0:
            raise ValueError("학습 자세 범위 초과")
        return features[:2]

    monkeypatch.setattr(CalibrationProfile, "predict_unclipped", predict)

    def observe(timestamp, x, y, *, confidence=1, eye=0.3, scale=0.14):
        session.feed(FrameObservation(timestamp, confidence, (x, y, 0, 0, 0, 0, 0, scale), eye))

    for index, (x, y) in enumerate(session.targets[:4]):
        start = 10.0 + index * 3
        session.advance(start)
        for i in range(90):
            observe(start + i / 30, x + 80, y - 20)
        session.advance(start + 3)
    assert session.offset == pytest.approx((-80, 20))
    observe(22.0, 400, 400)
    resume = 22.08
    if interruption == "camera_gap":
        resume = 22.28
    elif interruption == "tracking_loss":
        observe(22.04, 400, 400, confidence=0)
    elif interruption == "pose_rejection":
        observe(22.04, 400, 400, scale=-1)
    else:
        observe(22.04, 400, 400, eye=0.04)
    for delta in (0, 0.03, 0.06, 0.10):
        observe(resume + delta, 460, 400)
    assert len(session.baseline.errors) == len(session.corrected.errors) == 2
    first = session.point_samples.filtered[-1]
    target = session.targets[4]
    corrected = (session.corrected.dx[-1] + target[0], session.corrected.dy[-1] + target[1])
    if interruption == "blink":
        assert 400 < first[0] < 460
        assert corrected == pytest.approx((first[0] - 80, first[1] + 20))
    else:
        assert first == pytest.approx((460, 400))
        assert corrected == pytest.approx((380, 420))


def test_offset_cancel_keeps_partial_validation_distinct_from_a_complete_comparison():
    session = OffsetAccuracySession(1920, 1080, 0, _profile())
    for i in range(4):
        _feed_point(session, 1 + i * 3.1)
    assert session.target_label == "검증점 1/9"
    for step in range(40):
        session.feed(FrameObservation(13.4 + step / 30, 1, _features(), 0.3))
    session.abort()
    partial = session.report()
    assert partial["paired_frames"] > 0 and partial["metrics_include_unfinished_validation_point"]
    assert not partial["measurement_valid"] and not partial["complete"]
    assert partial["usable_validation_points"] == 0 and partial["aborted"]


def _feed_point(
    session: AccuracySession, start: float, *, offset=0.0, yaw=0.0, pitch=0.0, scale=0.14
):
    # 3s @ 30Hz with continuous valid tracking.
    before = session.index
    for step in range(120):
        timestamp = start + step / 30
        done = session.feed(
            FrameObservation(timestamp, 1, _features(offset, yaw, pitch, scale), 0.3)
        )
        if done or session.index > before:
            return timestamp
    raise AssertionError("validation point did not finish within expected frames")


@pytest.mark.parametrize("kind", list(AccuracyKind))
def test_validation_grids_include_holdouts_and_stay_within_nine_to_twenty_five(kind):
    fractions = validation_fractions(kind)
    assert len(fractions) == kind.value
    assert 9 <= kind.value <= 25
    session = AccuracySession(1920, 1080, 0, _profile(), kind=kind)
    assert len(session.targets) == kind.value
    assert any(session.holdout)
    calibration = {
        (round(x / 1919, 4), round(y / 1079, 4))
        for kind_cal in CalibrationKind
        for x, y in CalibrationSession(1920, 1080, 0, kind=kind_cal).targets
    }
    # Exact pixel targets for known calibration layouts must not cover every validation point.
    validation_pixels = {(round(x), round(y)) for x, y in session.targets}
    calibration_pixels = {
        (round(x), round(y))
        for kind_cal in CalibrationKind
        for x, y in CalibrationSession(1920, 1080, 0, kind=kind_cal).targets
    }
    assert validation_pixels - calibration_pixels
    assert calibration  # sanity


def test_three_second_fixation_advances_one_point_without_mutating_profile():
    profile = _profile()
    original = asdict(profile)
    session = AccuracySession(1920, 1080, 0, profile, kind=AccuracyKind.SPARSE)
    assert session.index == 0
    for step in range(90):
        assert not session.feed(FrameObservation(1 + step / 30, 1, _features(0.1), 0.3))
        assert session.index == 0
    # t-start = 3.0s exactly completes the fixation window.
    assert session.feed(FrameObservation(1 + 90 / 30, 1, _features(0.1), 0.3)) is False
    assert session.index == 1
    assert len(session.point_reports) == 1
    assert asdict(profile) == original
    point = session.point_reports[0]
    assert point["raw"]["error_median_px"] is not None
    assert point["filtered"]["error_median_px"] is not None
    assert point["raw"]["error_p90_px"] >= point["raw"]["error_median_px"]
    assert point["raw"]["bias_x_px"] is not None
    assert point["raw"]["bias_y_px"] is not None
    assert point["raw"]["tremor_rms_px"] is not None
    assert "features" not in point


def test_complete_session_records_raw_filtered_tracking_and_pose_bins(tmp_path):
    profile = _profile()
    before = deepcopy(asdict(profile))
    session = AccuracySession(
        1920,
        1080,
        0,
        profile,
        kind=AccuracyKind.SPARSE,
        environment_memo="desk lamp · 70cm · no glasses",
    )
    timestamp = 10.0
    poses = [
        (0.0, 0.0, 0.14),
        (-0.3, 0.0, 0.18),
        (0.3, 0.25, 0.09),
    ]
    for index in range(9):
        yaw, pitch, scale = poses[index % len(poses)]
        timestamp = _feed_point(
            session, timestamp + 0.05, offset=0.05 * (index - 4), yaw=yaw, pitch=pitch, scale=scale
        )
        assert len(session.point_reports) == index + 1
    assert session.completed
    report = session.finish()
    assert report["complete"] is True
    assert report["environment_memo"] == "desk lamp · 70cm · no glasses"
    assert report["date_utc"].endswith("+00:00") or report["date_utc"].endswith("Z")
    assert report["assistance"] == {"zoom": False, "snap": False, "jev": False, "click": False}
    assert report["stores_video"] is False
    assert report["stores_raw_features"] is False
    assert report["holdout_points"] >= 1
    assert report["overall_raw"]["error_median_px"] is not None
    assert report["overall_filtered"]["error_p90_px"] is not None
    assert report["overall_raw"]["bias_x_px"] is not None
    assert report["overall_filtered"]["tremor_rms_median_px"] is not None
    tracking = report["tracking"]
    assert tracking["frames_total"] > 0
    assert tracking["tracked_ratio"] == pytest.approx(
        tracking["frames_tracked"] / tracking["frames_total"]
    )
    assert tracking["excluded_ratio"] == pytest.approx(
        tracking["frames_excluded"] / tracking["frames_total"]
    )
    assert report["by_head_pose_distance"]
    for bucket in report["by_head_pose_distance"]:
        assert set(bucket) >= {"yaw", "pitch", "distance", "points", "raw", "filtered"}
        assert "features" not in bucket
    text = json.dumps(report)
    assert "face_landmarks" not in text
    assert '"features"' not in text
    path = save_accuracy_report(report, tmp_path / "accuracy.json")
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["check_kind"] == "gaze-accuracy-fixation"
    assert asdict(profile) == before
    with pytest.raises(ValueError, match="unlinked|new"):
        save_accuracy_report(report, path)


def test_excluded_frames_and_blink_recovery_resume_time_are_recorded():
    session = AccuracySession(1920, 1080, 0, _profile(), kind=AccuracyKind.SPARSE)
    # Establish open eyes, then blink, then reopen through recovery hysteresis.
    session.feed(FrameObservation(1.0, 1, _features(), 0.3))
    for step, openness in enumerate((0.05, 0.05, 0.05)):
        session.feed(FrameObservation(1.05 + step * 0.04, 1, _features(0.2), openness))
    assert session.frames_excluded >= 1
    assert session.blink_recovery.recovering
    for step, openness in enumerate((0.25, 0.3, 0.3, 0.3)):
        session.feed(FrameObservation(1.2 + step * 0.04, 1, _features(), openness))
    assert session.recovery_durations
    report = session.report()
    assert report["tracking"]["blink_recovery_count"] >= 1
    assert report["tracking"]["blink_recovery_resume_median_s"] is not None
    assert report["tracking"]["blink_recovery_resume_p90_s"] is not None
    assert report["tracking"]["excluded_ratio"] > 0


def test_save_rejects_payloads_that_embed_raw_features(tmp_path):
    report = AccuracySession(1920, 1080, 0, _profile()).report()
    report["features"] = [[0.1] * 8]
    with pytest.raises(ValueError, match="영상·원시 특징"):
        save_accuracy_report(report, tmp_path / "bad.json")
    assert not (tmp_path / "bad.json").exists()


@pytest.mark.parametrize("memo", [None, 123, "x" * 501])
def test_environment_memo_validation(memo):
    with pytest.raises(ValueError):
        AccuracySession(1920, 1080, 0, _profile(), environment_memo=memo)


def test_profile_screen_mismatch_is_rejected():
    with pytest.raises(ValueError, match="화면·카메라"):
        AccuracySession(1280, 720, 0, _profile())


def test_blink_does_not_restart_fixation_or_discard_preblink_samples():
    session = AccuracySession(1920, 1080, 0, _profile())
    for step in range(91):
        openness = 0.05 if 20 <= step <= 23 else 0.3
        session.feed(FrameObservation(10 + step / 30, 1, _features(0.1), openness))
    assert session.index == 1
    report = session.report()
    assert report["tracking"]["frames_excluded"] > 0
    assert report["by_eye_phase"]["other_accepted"]["raw"]["sample_count"] > 0
    assert report["by_eye_phase"]["after_eye_closure"]["raw"]["sample_count"] > 0
    assert report["points"][0]["quality"] == "usable"


def test_overall_p90_keeps_large_sample_errors_hidden_by_a_target_median():
    session = AccuracySession(1920, 1080, 0, _profile())
    x, y = session.targets[0]
    for step in range(91):
        # Most samples are exact; the last quarter of the sampling window misses by 320px.
        dx = 320 if step >= 73 else 0
        ex, ey = (x + dx - 960) / 400, (y - 540) / 300
        features = (ex, ey, ex, ey, 0, 0, 0, 0.14)
        session.feed(FrameObservation(10 + step / 30, 1, features, 0.3))
    report = session.report()
    assert report["overall_raw"]["error_median_px"] == pytest.approx(0, abs=0.001)
    assert report["overall_raw"]["error_p90_px"] == pytest.approx(320, abs=0.001)
    assert report["per_target_summary"]["raw"]["error_p90_px"] == pytest.approx(0, abs=0.001)
    assert report["overall_raw"]["sample_count"] == report["points"][0]["raw"]["sample_count"]


def test_no_tracking_finishes_fixed_windows_and_marks_the_measurement_invalid():
    session = AccuracySession(1920, 1080, 0, _profile())
    timestamp = 10.0
    for _ in range(9):
        timestamp = _feed_invalid_point(session, timestamp + 0.05)
    report = session.finish()
    assert report["complete"] and not report["measurement_valid"]
    assert report["usable_points"] == 0
    assert report["overall_raw"]["error_p90_px"] is None
    assert all(p["quality"] == "insufficient_valid_samples" for p in report["points"])


def _feed_invalid_point(session, start):
    before = session.index
    for step in range(100):
        timestamp = start + step / 30
        session.feed(FrameObservation(timestamp, 0))
        if session.index != before:
            return timestamp
    raise AssertionError("Invalid tracking must not restart the fixed fixation window")


def test_pose_bins_follow_each_sample_when_head_turns_within_one_fixation():
    session = AccuracySession(1920, 1080, 0, _profile())
    for step in range(91):
        yaw = -0.3 if step < 50 else 0.3
        session.feed(FrameObservation(10 + step / 30, 1, _features(yaw=yaw), 0.3))
    buckets = session.report()["by_head_pose_distance"]
    assert {bucket["yaw"] for bucket in buckets} == {"left", "right"}
    assert all(bucket["points"] == 1 and bucket["raw"]["sample_count"] > 0 for bucket in buckets)


def test_ui_clock_finishes_windows_without_fabricating_camera_samples():
    session = AccuracySession(1920, 1080, 0, _profile())
    session.advance(10)
    for index in range(9):
        done = session.advance(13 + index * 3)
        assert done is (index == 8)
    report = session.finish()
    assert report["complete"] and not report["measurement_valid"]
    assert report["tracking"]["frames_total"] == 0
    assert report["overall_raw"]["error_median_px"] is None
    assert all(point["raw"]["sample_count"] == 0 for point in report["points"])


def test_delayed_ui_tick_does_not_skip_unseen_targets_or_reassign_queued_frames():
    session = AccuracySession(1920, 1080, 0, _profile())
    session.advance(10)
    session.advance(40)
    assert session.index == 1 and session.started == 40
    session.feed(FrameObservation(39.9, 1, _features(), 0.3))
    assert not session.point_samples.raw
    assert session.report()["tracking"]["frames_excluded"] == 1
    session.advance(42.9)
    assert session.index == 1
    session.advance(43)
    assert session.index == 2


def test_first_target_partial_samples_remain_available_after_abort():
    session = AccuracySession(1920, 1080, 0, _profile())
    session.advance(10)
    for step in range(40):
        session.feed(FrameObservation(10 + step / 30, 1, _features(), 0.3))
    session.abort()
    report = session.report()
    assert session.has_results and report["metrics_include_unfinished_point"]
    assert report["aborted"] and not report["measurement_valid"]
    assert report["completed_points"] == 0
    assert report["overall_raw"]["sample_count"] > 0


def test_screen_clamp_does_not_hide_model_error_or_change_desktop_pointer_contract():
    profile = _profile()
    assert profile.predict_unclipped(_features(-4)) == (-640.0, -660.0)
    assert profile.predict(_features(-4)) == (0.0, 0.0)
    session = AccuracySession(1920, 1080, 0, profile)
    for step in range(91):
        session.feed(FrameObservation(10 + step / 30, 1, _features(-4), 0.3))
    report = session.report()
    model = report["overall_model_unclipped"]
    pointer = report["overall_raw"]
    assert model["sample_count"] == pointer["sample_count"] > 0
    assert model["error_median_px"] > pointer["error_median_px"]
    assert report["points"][0]["model_unclipped"]["error_p90_px"] == model["error_p90_px"]
    assert report["tracking"]["outside_screen_ratio"] == 1.0
    assert report["tracking"]["outside_screen_samples"] == model["sample_count"]
    assert report["holdout_metrics"]["model_unclipped"]["sample_count"] == model["sample_count"]


def test_model_and_screen_bounded_metrics_agree_for_in_bounds_predictions():
    session = AccuracySession(1920, 1080, 0, _profile())
    _feed_point(session, 10)
    report = session.report()
    assert report["overall_model_unclipped"] == report["overall_raw"]
    assert report["tracking"]["outside_screen_ratio"] == 0.0
