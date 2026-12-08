import queue
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from gaze_mouse import app, camera_worker
from gaze_mouse.benchmark import TargetingMethod
from gaze_mouse.camera_protocol import encode_message
from gaze_mouse.camera_worker import CameraWorker
from gaze_mouse.core import FrameObservation
from gaze_mouse.performance import PerformanceBackend, PerformanceRecorder


def test_reader_counts_processed_messages_before_latest_only_queue_overwrites(monkeypatch):
    clock = [10.0]
    meter = PerformanceRecorder(PerformanceBackend.PREVIEW, TargetingMethod.DIRECT, duration=1)
    meter.start(10)
    worker = CameraWorker(0, Path("unused"), performance=meter)
    packets = iter(
        encode_message("observation", FrameObservation(10 + i * 0.02, 1, (0.1,) * 8))
        for i in range(3)
    )

    def readline(limit):
        clock[0] += 0.02
        if clock[0] >= 10.06 - 0.001:
            worker.closing.set()
        return next(packets)

    monkeypatch.setattr(camera_worker, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    worker.process = SimpleNamespace(stdout=SimpleNamespace(readline=readline), poll=lambda: None)
    worker._read()
    assert worker.failure is None
    assert worker.mailbox.qsize() == 1
    assert worker.mailbox.get_nowait()[1].timestamp == 10.04
    with pytest.raises(queue.Empty):
        worker.mailbox.get_nowait()
    report = meter.report(11)
    assert report["received_observations"] == report["usable_received_observations"] == 3
    assert report["camera_ipc_sample_age"]["median_ms"] == 20
    assert report["gui_observations"] == 0


def test_synthetic_worker_cannot_populate_capture_performance():
    meter = PerformanceRecorder(PerformanceBackend.PREVIEW, TargetingMethod.DIRECT)
    with pytest.raises(ValueError, match="invalid_camera_performance"):
        CameraWorker(0, Path("unused"), synthetic=True, performance=meter)


def test_gui_keeps_frozen_blink_samples_out_of_direct_pointer_distribution(monkeypatch, tmp_path):
    qt = QApplication.instance() or QApplication([])
    clock = [10.0]
    meter = PerformanceRecorder(PerformanceBackend.PREVIEW, TargetingMethod.DIRECT, duration=1)
    window = app.MainWindow(
        preview=True,
        no_camera=True,
        data_dir=tmp_path,
        targeting=TargetingMethod.DIRECT,
        performance=meter,
    )
    window.input.clock = lambda: clock[0]
    monkeypatch.setattr(app, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    window.hide()
    window.profile = SimpleNamespace(
        predict_unclipped=lambda features, *, face_center=None: (100, 200)
    )
    window.session_calibrated = True
    window.input.arm(True)
    try:
        window.on_observation(FrameObservation(9.98, 1, (0.1,) * 8, 0.3))
        clock[0] = 10.03
        window.on_observation(FrameObservation(10.01, 1, (0.1,) * 8, 0.05))
        clock[0] = 10.08
        window.on_observation(FrameObservation(10.06, 1, (0.1,) * 8, 0.3))
        clock[0] = 10.12
        window.on_observation(FrameObservation(10.10, 1, (0.1,) * 8, 0.3))
        clock[0] = 10.22
        window.on_observation(FrameObservation(10.20, 1, (0.1,) * 8, 0.3))
        report = meter.report(11)
        assert report["movement_submissions"] == {
            "direct": 2,
            "snap": 0,
            "magnified": 0,
            "frozen": 3,
        }
        assert report["source_to_input_submission"]["direct"]["median_ms"] == 20
        assert report["source_to_input_submission"]["frozen"]["median_ms"] == 100
        assert report["gui_observations"] == 4
        assert report["input_tracking_continuity"] == {
            "seconds_from_window_start": 0.45,
            "full_window": False,
        }
        assert window.input.backend.events == [("move", 100, 200)] * 5
        assert report["button_down"] == {
            "left": {"attempted": 0, "submitted": 0},
            "right": {"attempted": 0, "submitted": 0},
        }
        assert window.camera is None
        assert not report["release_acceptance_verified"]
    finally:
        window.close()
        qt.processEvents()


def test_meter_never_activates_for_the_visible_control_panel(window):
    meter = PerformanceRecorder(PerformanceBackend.PREVIEW, window.targeting)
    window.performance = window.input.performance = meter
    point = window.mapToGlobal(window.rect().center())
    window.profile = SimpleNamespace(
        predict_unclipped=lambda features, *, face_center=None: (
            point.x() * window.dpr,
            point.y() * window.dpr,
        )
    )
    window.session_calibrated = True
    window.input.arm(True)
    window.on_observation(FrameObservation(time.monotonic(), 1, (0.1,) * 8, 0.3))
    report = meter.report(time.monotonic())
    assert not report["started"]
    assert report["input_tracking_continuity"]["seconds_from_window_start"] is None
    assert window.input.backend.events == []


def test_preview_window_rejects_native_measurement_label_before_input_initialization(tmp_path):
    meter = PerformanceRecorder(PerformanceBackend.NATIVE, TargetingMethod.DIRECT)
    with pytest.raises(ValueError, match="context_mismatch"):
        app.MainWindow(
            preview=True,
            no_camera=True,
            data_dir=tmp_path,
            targeting=TargetingMethod.DIRECT,
            performance=meter,
        )
