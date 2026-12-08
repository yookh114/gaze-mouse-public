import json
import threading

import pytest

from gaze_mouse.benchmark import TargetingMethod
from gaze_mouse.core import CameraPipelineSample
from gaze_mouse.performance import MovementKind, PerformanceBackend, PerformanceRecorder


def recorder(**kwargs):
    return PerformanceRecorder(PerformanceBackend.PREVIEW, TargetingMethod.DIRECT, **kwargs)


def test_pipeline_counters_keep_skipped_replies_visible_and_restart_separate():
    meter = recorder(duration=4)
    meter.start(10)
    camera, replacement = object(), object()

    def receive(callback_at, offered, completed, stream=camera):
        meter.camera_observation(
            callback_at - 0.025,
            callback_at + 0.005,
            usable=True,
            pipeline=CameraPipelineSample(offered, completed, callback_at),
            stream=stream,
        )

    receive(10.1, 4, 3)
    receive(11.1, 34, 28)  # Only two replies, despite 25 callbacks in their interval.
    receive(11.2, 35, 28)  # Corrupt or repeated callback counter.
    receive(12.0, 6, 2, replacement)
    receive(13.0, 36, 25, replacement)
    report = meter.report(14)
    pipeline = report["camera_pipeline"]
    assert report["received_observations"] == 5 and report["rejected_timing"] == 1
    assert pipeline["streams_observed"] == 2 and pipeline["sampled_span_seconds"] == 2
    assert pipeline["offered_between_samples"] == 60 and pipeline["offered_rate_hz"] == 30
    assert pipeline["completed_between_samples"] == 48 and pipeline["completed_rate_hz"] == 24
    assert pipeline["capture_timestamp_to_callback"]["median_ms"] == 25
    assert pipeline["callback_to_reader"]["median_ms"] == 5


def test_no_activation_never_becomes_a_hardware_performance_result(tmp_path):
    meter = recorder()
    meter.camera_observation(1, 1.02, usable=True)
    meter.gui_observation(1, 1.03)
    meter.move_completed(1, attempted_at=1.03, finished_at=1.04, kind=MovementKind.DIRECT)
    meter.save(tmp_path / "empty.json", 2)
    report = json.loads((tmp_path / "empty.json").read_text())
    assert (
        report["started"]
        is report["window_complete"]
        is report["release_acceptance_verified"]
        is False
    )
    assert report["received_observations"] == report["gui_observations"] == 0
    assert report["camera_ipc_rate_hz"] is report["gui_rate_hz"] is None
    assert report["source_to_input_submission"]["direct"]["median_ms"] is None


def test_all_receiver_frames_are_counted_independently_of_gui_drops_and_tracking_quality():
    meter = recorder(duration=1)
    meter.start(10)
    for index in range(30):
        timestamp = 10 + index / 30
        meter.camera_observation(timestamp, timestamp + 0.01, usable=index < 25)
    for index in range(20):
        timestamp = 10 + index / 20
        meter.gui_observation(timestamp, timestamp + 0.02)
    report = meter.report(11)
    assert report["window_complete"]
    assert (
        report["received_observations"],
        report["usable_received_observations"],
        report["gui_observations"],
    ) == (30, 25, 20)
    assert (report["camera_ipc_rate_hz"], report["gui_rate_hz"]) == (30, 20)
    assert report["camera_ipc_sample_age"] == {
        "count": 30,
        "retained_count": 30,
        "distribution_complete": True,
        "distribution_scope": "first_36000_values",
        "median_ms": 10.0,
        "minimum_ms": 10.0,
        "maximum_ms": 10.0,
    }
    assert report["gui_handler_sample_age"]["median_ms"] == 20
    assert not report["release_acceptance_verified"]


def test_direct_snap_magnified_and_frozen_movements_have_separate_distributions():
    meter = recorder(duration=1)
    meter.start(10)
    for index, kind in enumerate(MovementKind):
        meter.move_completed(9.9, attempted_at=10, finished_at=10 + index / 10, kind=kind)
    report = meter.report(11)
    assert report["movement_submissions"] == {kind.value: 1 for kind in MovementKind}
    assert {
        kind: data["median_ms"] for kind, data in report["source_to_input_submission"].items()
    } == {
        "direct": 100.0,
        "snap": 200.0,
        "magnified": 300.0,
        "frozen": 400.0,
    }
    assert report["input_backend"] == "preview-recording"


def test_boundary_crossing_slow_input_is_not_hidden_or_reclassified_as_fast():
    meter = recorder(duration=1)
    meter.start(0)
    meter.move_completed(0.8, attempted_at=0.95, finished_at=1.3, kind=MovementKind.DIRECT)
    meter.input_failed(0.98)
    meter.camera_observation(1, 1.1, usable=True)
    report = meter.report(1.4)
    assert report["late_input_completions"] == report["input_submission_errors"] == 1
    assert report["source_to_input_submission"]["direct"]["median_ms"] == 500
    assert report["received_observations"] == 0
    assert report["observed_seconds"] == 1
    with pytest.raises(ValueError, match="clock_regressed"):
        meter.report(1.2)


@pytest.mark.parametrize("bad", [True, -1, float("nan"), float("inf"), "1"])
def test_invalid_or_future_source_is_rejected_not_converted_to_zero_latency(bad):
    meter = recorder(duration=1)
    meter.start(0)
    meter.camera_observation(bad, 0.5, usable=False)
    meter.gui_observation(bad, 0.5)
    meter.move_completed(bad, attempted_at=0.5, finished_at=0.5, kind=MovementKind.DIRECT)
    report = meter.report(1)
    assert report["rejected_timing"] == 3
    assert report["camera_ipc_sample_age"]["median_ms"] is None
    assert report["gui_handler_sample_age"]["median_ms"] is None
    assert report["source_to_input_submission"]["direct"]["median_ms"] is None
    assert report["movement_submissions"]["direct"] == 1


def test_future_source_and_regressed_report_are_not_accepted():
    meter = recorder(duration=1)
    meter.start(10)
    meter.camera_observation(10.1, 10, usable=False)
    meter.gui_observation(10.1, 10)
    meter.move_completed(10.1, attempted_at=10, finished_at=10, kind=MovementKind.DIRECT)
    assert meter.report(11)["rejected_timing"] == 3
    with pytest.raises(ValueError):
        meter.report(9)


@pytest.mark.parametrize("duration", [0, 601, True, "1", float("nan"), float("inf")])
def test_invalid_measurement_window_refused(duration):
    with pytest.raises(ValueError):
        recorder(duration=duration)


def test_bounded_distribution_reports_omitted_samples_and_all_count_extremes():
    meter = recorder(duration=1)
    meter.start(0)
    for _ in range(36000):
        meter.move_completed(0, attempted_at=0, finished_at=0.01, kind=MovementKind.DIRECT)
    meter.move_completed(0, attempted_at=0, finished_at=0.9, kind=MovementKind.DIRECT)
    summary = meter.report(1)["source_to_input_submission"]["direct"]
    assert summary == {
        "count": 36001,
        "retained_count": 36000,
        "distribution_complete": False,
        "distribution_scope": "first_36000_values",
        "median_ms": 10.0,
        "minimum_ms": 10.0,
        "maximum_ms": 900.0,
    }


def test_concurrent_gui_and_receiver_updates_are_consistent_and_report_has_no_raw_samples(tmp_path):
    meter = recorder(duration=1)
    meter.start(0)
    barrier = threading.Barrier(3)

    def add_gui():
        barrier.wait()
        for _ in range(1000):
            meter.gui_observation(0, 0.02)

    def add_receiver():
        barrier.wait()
        for _ in range(1000):
            meter.camera_observation(0, 0.01, usable=True)

    workers = [threading.Thread(target=add_gui), threading.Thread(target=add_receiver)]
    for thread in workers:
        thread.start()
    barrier.wait()
    for thread in workers:
        thread.join(2)
        assert not thread.is_alive()
    path = tmp_path / "report.json"
    meter.save(path, 1)
    saved = path.read_bytes()
    report = json.loads(saved)
    assert (report["gui_observations"], report["received_observations"]) == (1000, 1000)
    assert set(report["camera_ipc_sample_age"]) == {
        "count",
        "retained_count",
        "distribution_complete",
        "distribution_scope",
        "median_ms",
        "minimum_ms",
        "maximum_ms",
    }
    assert all(
        set(data) == set(report["camera_ipc_sample_age"])
        for data in report["source_to_input_submission"].values()
    )
    with pytest.raises(ValueError, match="existing evidence"):
        meter.save(path, 1)
    assert path.read_bytes() == saved
