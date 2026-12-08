import time
from dataclasses import replace
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication, QPushButton

from gaze_mouse.benchmark import TargetingMethod
from gaze_mouse.core import (
    ClickPath,
    ControlMode,
    FrameObservation,
    GestureEvent,
    Rect,
    TargetCandidate,
    TargetDecision,
)
from gaze_mouse.performance import PerformanceBackend, PerformanceRecorder
from gaze_mouse.semantic import PendingSelection
from gaze_mouse.session import PendingClick


def test_ui_starts_paused_without_camera(window):
    assert window.camera is None
    assert not window.input.active
    assert window.input.backend.events == []
    assert set(window.buttons) == set(window.findChildren(QPushButton))


def test_privacy_gate_keeps_camera_closed(window, blocked_camera):
    window.start_camera()
    assert window.camera is None
    assert not window.input.active
    assert "외부 진단 통신" in window.message
    assert window.input.backend.events == []


@pytest.mark.parametrize("targeting", list(TargetingMethod))
def test_comparison_strategy_never_removes_privacy_gate(window, targeting, blocked_camera):
    window.targeting = targeting
    window.start_camera()
    assert window.camera is None
    assert not window.input.active
    assert window.input.backend.events == []


@pytest.mark.parametrize("targeting", [TargetingMethod.DIRECT, TargetingMethod.MAGNIFY])
def test_nonsemantic_strategy_skips_uia_and_jev(window, monkeypatch, targeting):
    window.targeting = targeting
    zooms = []
    monkeypatch.setattr(window, "open_zoom", lambda: zooms.append(True))
    monkeypatch.setattr("gaze_mouse.app.AccessibilityWorker", lambda: pytest.fail("No UIA query"))
    window.semantic_tick(time.monotonic())
    assert zooms == ([True] if targeting is TargetingMethod.MAGNIFY else [])
    assert window.accessibility is None
    assert window.resolver.pending is None
    assert window.online.busy is False


def test_tracking_loss_releases_drag_and_cancels_ui(window):
    window.input.arm(True)
    window.input.set_mode(ControlMode.DRAG)
    window.input.gesture(GestureEvent.LEFT)
    window.on_observation(FrameObservation(time.monotonic(), 0))
    assert not window.input.active
    assert window.input.backend.events == [("left", True), ("left", False)]
    assert window.target is None


@pytest.mark.parametrize("width", [380, 900])
def test_failed_button_release_keeps_restart_paused_with_visible_recovery_feedback(
    window, monkeypatch, tmp_path, width
):
    clock = [10.0]
    blocked = [True]
    button = window.input.backend.button

    def release_failure(name, down):
        if not down and blocked[0]:
            raise OSError("synthetic button release blocked")
        button(name, down)

    monkeypatch.setattr(window.input.backend, "button", release_failure)
    monkeypatch.setattr("gaze_mouse.app.time", SimpleNamespace(monotonic=lambda: clock[0]))
    window.input.clock = lambda: clock[0]
    window.profile = SimpleNamespace()
    window.session_calibrated = True
    window.latest = FrameObservation(clock[0], 1)
    window.resize(width, 650)
    assert window.input.arm(True)
    window.input.set_mode(ControlMode.DRAG)
    window.input.gesture(GestureEvent.LEFT)
    window.pause()
    window.toggle_control()
    assert (window.input.active, window.input.held, window.input.backend.events) == (
        False,
        {"left"},
        [("left", True)],
    )
    assert "버튼 해제" in window.message and "다시 시도" in window.message
    assert window.summary.text() == window.summary.accessibleDescription() == window.message
    assert window.control_button.text() == "제어 시작"
    QApplication.processEvents()
    assert window.summary.height() >= window.summary.heightForWidth(window.summary.width())
    assert window.grab().save(str(tmp_path / "blocked-restart.png"))

    blocked[0] = False
    window.toggle_control()
    assert (window.input.active, window.input.held, window.input.backend.events) == (
        True,
        set(),
        [("left", True), ("left", False)],
    )
    assert window.summary.text() == window.summary.accessibleDescription() == "미리보기 제어 중"


def test_display_change_prevents_rearming(window):
    window.display_changed()
    window.latest = FrameObservation(time.monotonic(), 1, (0.1,) * 8)
    window.toggle_control()
    assert not window.input.active
    assert window.calibration is None


@pytest.mark.parametrize("property_name", ["geometry", "logicalDotsPerInch", "physicalDotsPerInch"])
def test_display_notification_aborts_calibration_and_restores_restart_guidance(
    window, property_name
):
    window.timer.stop()
    window.latest = FrameObservation(time.monotonic(), 1, (0.1,) * 8)
    window.begin_calibration()
    assert window.calibration is not None and not window.isVisible()
    window.gaze = window.overlay.point = (100, 200)
    getattr(window.screen, property_name + "Changed").emit(getattr(window.screen, property_name)())
    assert (
        window.display_invalid,
        window.input.active,
        window.profile,
        window.calibration,
        window.overlay.calibration,
        window.gaze,
        window.overlay.point,
    ) == (True, False, None, None, None, None, None)
    assert window.isVisible() and not window.overlay.isVisible()
    assert "다시 시작" in window.summary.text() and "18점 보정" in window.summary.text()
    assert window.summary.text() == window.summary.accessibleDescription()
    assert not window.control_button.isEnabled()
    assert not window.zoom_button.isEnabled()
    assert not window.camera_button.isEnabled()
    assert not any(button.isEnabled() for button in window.mode_buttons.values())
    assert not any(
        button.isEnabled()
        for button in window.findChildren(QPushButton)
        if button in window.calibration_buttons
    )
    assert window.settings_button.isEnabled()
    assert window.input.backend.events == []


@pytest.mark.parametrize("points", [9, 18, 25])
def test_invalid_display_rejects_direct_calibration_entry(window, points):
    from gaze_mouse.session import CalibrationKind

    window.timer.stop()
    window.display_changed()
    window.latest = FrameObservation(time.monotonic(), 1, (0.1,) * 8)
    window.begin_calibration(CalibrationKind(points))
    assert (window.calibration, window.overlay.calibration, window.input.active) == (
        None,
        None,
        False,
    )
    assert window.isVisible() and not window.overlay.isVisible()
    assert "다시 시작" in window.message and "18점 보정" in window.message
    assert window.input.backend.events == []


def test_display_change_releases_drag_and_discards_queued_zoom(window, monkeypatch):
    window.timer.stop()
    callbacks = []
    monkeypatch.setattr(
        "gaze_mouse.app.QTimer",
        SimpleNamespace(singleShot=lambda delay, callback: callbacks.append(callback)),
    )
    monkeypatch.setattr(
        window.screen, "grabWindow", lambda *args: pytest.fail("Stale display must not capture")
    )
    window.input.clock = lambda: 10
    window.input.arm(True)
    window.input.set_mode(ControlMode.DRAG)
    window.input.gesture(GestureEvent.LEFT)
    window.gaze = window.overlay.point = (100, 200)
    window.open_zoom()
    assert window.zoom_pending and len(callbacks) == 1
    window.display_changed()
    callbacks[0]()
    window.on_observation(FrameObservation(time.monotonic(), 1, (0.1,) * 8))
    assert (
        window.input.active,
        window.input.held,
        window.input.mode,
        window.zoom_pending,
        window.overlay.zoom_source,
        window.gaze,
        window.overlay.point,
    ) == (False, set(), ControlMode.NORMAL, False, None, None, None)
    assert window.isVisible() and not window.overlay.isVisible()
    assert window.input.backend.events == [("left", True), ("left", False)]


def test_display_change_discards_a_click_awaiting_uia_confirmation(window, monkeypatch):
    window.timer.stop()
    monkeypatch.setattr("gaze_mouse.app.foreground_id", lambda: 7)
    candidate = TargetCandidate("a", "OK", "Button", Rect(80, 80, 120, 120))
    window.latest = FrameObservation(time.monotonic(), 1, (0.1,) * 8)
    window.gaze = window.target_gaze = (100, 100)
    window.target = candidate
    window.candidates = [candidate]
    window.candidates_window = 7
    window.pending_click = PendingClick(candidate, GestureEvent.LEFT, 10, 7, window.gaze, 11)
    window.accessibility = FakeAccessibility()
    window.accessibility.result = (11, [candidate], 7, None)
    window.input.arm(True)
    window.display_changed()
    window.service_tick(10.1)
    assert (window.input.active, window.pending_click, window.target, window.overlay.target) == (
        False,
        None,
        None,
        None,
    )
    assert window.input.backend.events == []


def test_invalid_display_cannot_reload_an_old_coordinate_profile(window, monkeypatch):
    window.display_changed()
    monkeypatch.setattr(
        "gaze_mouse.app.CalibrationProfile.load",
        lambda *args: pytest.fail("Old screen geometry must not reload a profile"),
    )
    window.load_profile()
    assert (window.profile, window.input.active) == (None, False)


@pytest.mark.parametrize("property_name", ["geometry", "logicalDotsPerInch", "physicalDotsPerInch"])
def test_closed_window_does_not_reopen_for_display_notification(window, property_name):
    window.close()
    getattr(window.screen, property_name + "Changed").emit(getattr(window.screen, property_name)())
    assert not window.isVisible() and not window.overlay.isVisible()
    assert window.input.stopped.is_set() and window.input.backend.events == []


@pytest.mark.parametrize("width", [380, 900])
def test_mode_button_release_failure_stops_control_and_exposes_retry(
    window, monkeypatch, tmp_path, width
):
    blocked = [True]
    button = window.input.backend.button

    def release_failure(name, down):
        if not down and blocked[0]:
            raise OSError("synthetic mode release failure")
        button(name, down)

    monkeypatch.setattr(window.input.backend, "button", release_failure)
    monkeypatch.setattr("gaze_mouse.app.time", SimpleNamespace(monotonic=lambda: 10))
    window.input.clock = lambda: 10
    window.latest = FrameObservation(10, 1)
    window.profile = SimpleNamespace()
    window.session_calibrated = True
    window.resize(width, 650)
    window.input.arm(True)
    window.input.set_mode(ControlMode.DRAG)
    window.input.gesture(GestureEvent.LEFT)
    window.zoom_pending = True
    window.mode_buttons[ControlMode.SCROLL].click()
    assert (window.input.active, window.input.mode, window.input.held, window.zoom_pending) == (
        False,
        ControlMode.NORMAL,
        {"left"},
        False,
    )
    assert "입력 오류" in window.message and "다시 시도" in window.message
    assert window.summary.text() == window.summary.accessibleDescription() == window.message
    assert window.control_button.text() == "제어 시작"
    assert {mode for mode, widget in window.mode_buttons.items() if widget.isChecked()} == {
        ControlMode.NORMAL
    }
    QApplication.processEvents()
    assert window.summary.height() >= window.summary.heightForWidth(window.summary.width())
    assert window.grab().save(str(tmp_path / "mode-error.png"))
    assert window.input.backend.events == [("left", True)]
    blocked[0] = False
    window.toggle_control()
    assert (window.input.active, window.input.held, window.input.backend.events) == (
        True,
        set(),
        [("left", True), ("left", False)],
    )


def test_mode_change_cancels_queued_zoom_capture(window, monkeypatch):
    callbacks = []
    monkeypatch.setattr(
        "gaze_mouse.app.QTimer",
        SimpleNamespace(singleShot=lambda delay, callback: callbacks.append(callback)),
    )
    monkeypatch.setattr(
        window.screen, "grabWindow", lambda *args: pytest.fail("Cancelled zoom must not capture")
    )
    window.input.arm(True)
    window.gaze = (100, 200)
    window.open_zoom()
    assert window.zoom_pending and len(callbacks) == 1
    window.set_mode(ControlMode.SCROLL)
    assert not window.zoom_pending
    callbacks[0]()
    assert (window.input.active, window.input.mode, window.overlay.zoom_source) == (
        True,
        ControlMode.SCROLL,
        None,
    )
    assert window.input.backend.events == []


@pytest.mark.parametrize("cancel", ["mode", "pause", "toggle"])
def test_cancelled_zoom_callback_cannot_replace_a_new_request(window, monkeypatch, cancel):
    callbacks, captures = [], []
    image = QPixmap(16, 16)
    image.fill()
    monkeypatch.setattr(
        "gaze_mouse.app.QTimer",
        SimpleNamespace(singleShot=lambda delay, callback: callbacks.append(callback)),
    )
    monkeypatch.setattr(window.screen, "grabWindow", lambda *args: captures.append(args) or image)
    window.input.clock = lambda: 10
    window.input.arm(True)
    window.gaze = (100, 200)
    window.open_zoom()
    if cancel == "mode":
        window.set_mode(ControlMode.NORMAL)
    elif cancel == "pause":
        window.pause()
        window.input.arm(True)
    else:
        window.toggle_zoom()
    window.gaze = (window.width_px * 0.6, window.height_px * 0.6)
    expected_center = window.gaze
    window.open_zoom()
    assert len(callbacks) == 2 and window.zoom_pending and not window.overlay.isVisible()
    callbacks[0]()
    assert (captures, window.zoom_pending, window.overlay.zoom_source) == ([], True, None)
    assert not window.overlay.isVisible()
    callbacks[1]()
    assert len(captures) == 1 and not window.zoom_pending
    assert all(abs(a - b) <= 1 for a, b in zip(window.overlay.zoom_source.center, expected_center))
    assert window.overlay.isVisible() and window.input.backend.events == []


def test_queued_zoom_does_not_capture_or_show_overlay_during_close(window, monkeypatch):
    callbacks = []
    monkeypatch.setattr(
        "gaze_mouse.app.QTimer",
        SimpleNamespace(singleShot=lambda delay, callback: callbacks.append(callback)),
    )
    monkeypatch.setattr(
        window.screen, "grabWindow", lambda *args: pytest.fail("Closing app must not capture")
    )
    window.input.arm(True)
    window.gaze = (100, 200)
    window.open_zoom()
    monkeypatch.setattr(window, "closing", True)
    callbacks[0]()
    assert not window.overlay.isVisible()
    assert window.input.backend.events == []


def test_calibration_entry_and_cancel_without_mouse(window):
    window.latest = FrameObservation(time.monotonic(), 1, (0.1,) * 8, 0.3)
    window.toggle_control()
    assert window.calibration is not None
    assert not window.input.active
    window.toggle_control()
    assert window.calibration is None
    assert not window.input.active


def test_wink_button_updates_detector_and_settings(window):
    window.wink_button.click()
    assert window.settings.wink_click and window.gestures.wink_enabled
    assert window.wink_button.text() == "윙크 클릭: 켜짐"
    window.wink_button.click()
    assert not window.settings.wink_click and not window.gestures.wink_enabled


class FakeAccessibility:
    stuck = False

    def __init__(self):
        self.result = None
        self.generation = 10

    def request(self, *args):
        self.generation += 1
        return self.generation

    def poll(self):
        result, self.result = self.result, None
        return result

    def close(self):
        pass


@pytest.mark.parametrize("second", [None, Rect(230, 80, 270, 120)])
def test_clear_outside_candidate_opens_precision_without_api_or_input(window, monkeypatch, second):
    monkeypatch.setattr("gaze_mouse.app.foreground_id", lambda: 7)
    zooms = []
    monkeypatch.setattr(window, "open_zoom", lambda: zooms.append(True))
    window.online = SimpleNamespace(
        request=lambda *args, **kwargs: pytest.fail("No Jev request for an unambiguous candidate"),
        poll=lambda: None,
        busy=False,
    )
    now = time.monotonic()
    window.accessibility = FakeAccessibility()
    window.candidates = [TargetCandidate("a", "OK", "Button", Rect(80, 80, 120, 120))]
    if second is not None:
        window.candidates.append(TargetCandidate("b", "Cancel", "Button", second))
    window.candidates_at, window.candidates_window = now, 7
    window.gaze = (140, 100)
    window.settings.jev_enabled = window.settings.jev_consent = True
    window.key = "test-key-not-sent"
    window.semantic_tick(now)
    assert zooms == []
    window.semantic_tick(now + 0.25)
    assert zooms == [True]
    assert window.target is window.resolver.pending is None
    assert window.input.backend.events == []


def test_semantic_pipeline_uses_one_candidate_stability_window_before_mock_online_request(
    window, monkeypatch
):
    clock = [10.0]
    monkeypatch.setattr("gaze_mouse.app.time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr("gaze_mouse.app.foreground_id", lambda: 7)
    window.hide()
    window.input.clock = lambda: clock[0]
    window.input.arm(True)
    window.profile = SimpleNamespace(
        predict_unclipped=lambda features, *, face_center=None: (100, 100)
    )
    window.session_calibrated = True
    window.accessibility = FakeAccessibility()
    window.candidates = [
        TargetCandidate("a", "OK", "Button", Rect(80, 80, 120, 120)),
        TargetCandidate("b", "Cancel", "Button", Rect(85, 80, 125, 120)),
    ]
    window.candidates_window = 7
    window.settings.jev_enabled = window.settings.jev_consent = True
    window.key = "test-key-not-sent"
    requests = []

    def request(*args, **kwargs):
        requests.append((args, kwargs))
        return True

    window.online = SimpleNamespace(request=request, poll=lambda: None, busy=False)
    for timestamp in (10, 10.249):
        clock[0] = window.candidates_at = timestamp
        window.on_observation(FrameObservation(timestamp, 1, (0.1,) * 8, 0.3))
        assert requests == []
    clock[0] = window.candidates_at = 10.25
    window.on_observation(FrameObservation(10.25, 1, (0.1,) * 8, 0.3))
    assert len(requests) == 1
    assert requests[0][0] == (
        window.resolver.pending.generation,
        window.candidates,
        (100, 100),
        "test-key-not-sent",
    )
    assert requests[0][1] == {"assistance": False}
    assert window.input.backend.events == [("move", 100, 100)] * 3


@pytest.mark.parametrize("targeting", list(TargetingMethod))
def test_early_semantic_inspection_preserves_direct_and_magnify_mode_dwell(
    window, monkeypatch, targeting
):
    clock = [10.0]
    monkeypatch.setattr("gaze_mouse.app.time", SimpleNamespace(monotonic=lambda: clock[0]))
    window.hide()
    window.targeting = targeting
    window.input.clock = lambda: clock[0]
    window.input.arm(True)
    window.profile = SimpleNamespace(
        predict_unclipped=lambda features, *, face_center=None: (100, 200)
    )
    window.session_calibrated = True
    inspected = []
    monkeypatch.setattr(window, "semantic_tick", inspected.append)
    for timestamp in (10, 10.1, 10.249):
        clock[0] = timestamp
        window.on_observation(FrameObservation(timestamp, 1, (0.1,) * 8, 0.3))
    assert inspected == ([10, 10.1, 10.249] if targeting is TargetingMethod.SEMANTIC else [])
    for timestamp in (10.45, 10.60, 10.701):
        clock[0] = timestamp
        window.on_observation(FrameObservation(timestamp, 1, (0.1,) * 8, 0.3))
    assert inspected == (
        [10, 10.1, 10.249, 10.45, 10.60, 10.701]
        if targeting is TargetingMethod.SEMANTIC
        else [10.701]
    )


@pytest.mark.parametrize("busy", [False, True])
def test_network_indicator_tracks_choice_job_even_after_selection_was_cancelled(window, busy):
    window.message = "확대 정밀 선택"
    window.resolver.cancel()
    window.online = SimpleNamespace(poll=lambda: None, busy=busy)
    window.tick()
    assert ("인터넷 사용 중: Jev 대상 선택 요청 종료 대기" in window.status.text()) is busy
    assert window.resolver.pending is None
    assert not window.input.active and window.input.backend.events == []


def test_choice_network_indicator_clears_when_cancelled_job_finishes(window):
    window.message = "확대 정밀 선택"
    window.resolver.cancel()
    window.online = SimpleNamespace(poll=lambda: None, busy=True)
    window.tick()
    assert not window.network_status.isHidden()
    assert "Jev 대상 선택 요청 종료 대기" in window.status.text()
    window.online.busy = False
    window.tick()
    assert window.network_status.isHidden()
    assert window.status.text() == "확대 정밀 선택"
    assert window.input.backend.events == []


def test_semantic_inspection_does_not_start_during_zoom_cooldown(window, monkeypatch):
    clock = [10.0]
    monkeypatch.setattr("gaze_mouse.app.time", SimpleNamespace(monotonic=lambda: clock[0]))
    window.hide()
    window.input.clock = lambda: clock[0]
    window.input.arm(True)
    window.profile = SimpleNamespace(
        predict_unclipped=lambda features, *, face_center=None: (100, 200)
    )
    window.session_calibrated = True
    window.zoom_cooldown = 11
    inspected = []
    monkeypatch.setattr(window, "semantic_tick", inspected.append)
    for timestamp in (10, 10.2, 10.4, 10.6, 10.8, 10.999, 11):
        clock[0] = timestamp
        window.on_observation(FrameObservation(timestamp, 1, (0.1,) * 8, 0.3))
    assert inspected == []
    clock[0] = 11.001
    window.on_observation(FrameObservation(clock[0], 1, (0.1,) * 8, 0.3))
    assert inspected == [11.001]


def test_moving_gaze_over_empty_ui_does_not_open_zoom_before_new_stability_window(
    window, monkeypatch
):
    clock = [10.0]
    point = [(100, 200)]
    monkeypatch.setattr("gaze_mouse.app.time", SimpleNamespace(monotonic=lambda: clock[0]))
    window.hide()
    window.input.clock = lambda: clock[0]
    window.input.arm(True)
    window.profile = SimpleNamespace(
        predict_unclipped=lambda features, *, face_center=None: point[0]
    )
    window.session_calibrated = True
    window.filters = [SimpleNamespace(update=lambda value, timestamp: value)] * 2
    window.accessibility = FakeAccessibility()
    zooms = []
    monkeypatch.setattr(window, "open_zoom", lambda: zooms.append(clock[0]))
    for timestamp, gaze in ((10, (100, 200)), (10.2, (126, 200)), (10.449, (126, 200))):
        clock[0] = window.candidates_at = timestamp
        point[0] = gaze
        window.on_observation(FrameObservation(timestamp, 1, (0.1,) * 8, 0.3))
        assert zooms == []
    clock[0] = window.candidates_at = 10.45
    window.on_observation(FrameObservation(clock[0], 1, (0.1,) * 8, 0.3))
    assert zooms == [10.45]
    assert window.resolver.pending is None and window.online.busy is False
    assert window.input.backend.events == [("move", 100, 200)] + [("move", 126, 200)] * 3


@pytest.mark.parametrize("failure", ["construct", "start"])
@pytest.mark.parametrize("error_type", [OSError, RuntimeError])
def test_uia_startup_failure_opens_precision_without_stopping_basic_input(
    window, monkeypatch, failure, error_type
):
    lifecycle = []

    class FailingAccessibility(FakeAccessibility):
        def __init__(self):
            if failure == "construct":
                raise error_type("private details must not reach the status")
            super().__init__()

        def start(self):
            lifecycle.append("start")
            raise error_type("private details must not reach the status")

        def close(self):
            lifecycle.append("close")

    monkeypatch.setattr("gaze_mouse.app.AccessibilityWorker", FailingAccessibility)
    window.gaze = (100, 200)
    window.input.arm(True)
    monkeypatch.setattr(window, "open_zoom", lambda: lifecycle.append("zoom"))
    window.semantic_tick(time.monotonic())
    assert lifecycle == (["zoom"] if failure == "construct" else ["start", "close", "zoom"])
    assert window.accessibility is None
    assert window.input.active
    assert window.input.backend.events == []
    assert window.online.busy is False and window.resolver.pending is None
    assert window.message == "UI 후보 조회 시작 실패 · 확대 정밀 선택"
    window.input.move((100, 200))
    assert window.input.backend.events == [("move", 100, 200)]


def test_uia_startup_cleanup_failure_keeps_error_visible_instead_of_claiming_recovery(
    window, monkeypatch
):
    class FailingCleanup(FakeAccessibility):
        def start(self):
            raise OSError("start failure")

        def close(self):
            raise RuntimeError("cleanup failure")

    worker = FailingCleanup()
    monkeypatch.setattr("gaze_mouse.app.AccessibilityWorker", lambda: worker)
    monkeypatch.setattr(window, "open_zoom", lambda: pytest.fail("Cleanup must finish first"))
    with pytest.raises(RuntimeError, match="cleanup failure"):
        window.semantic_tick(time.monotonic())
    assert window.accessibility is worker
    # The window fixture must be able to close its retained test worker afterward.
    worker.close = lambda: None


def prepare_click(window, monkeypatch):
    monkeypatch.setattr("gaze_mouse.app.foreground_id", lambda: 7)
    now = time.monotonic()
    target = TargetCandidate("button", "Test", "Button", Rect(100, 100, 144, 144))
    window.gaze = (122, 122)
    window.latest = FrameObservation(now, 1)
    window.input.arm(True)
    window.accessibility = FakeAccessibility()
    window.pending_click = PendingClick(target, GestureEvent.LEFT, now, 7, window.gaze)
    return now, target


@pytest.mark.parametrize("event", [GestureEvent.LEFT, GestureEvent.RIGHT])
@pytest.mark.parametrize("name", ["열기", "삭제", "결제"])
def test_one_user_gesture_requests_click_without_label_based_confirmation(
    window, monkeypatch, event, name
):
    clock = [10.0]
    monkeypatch.setattr("gaze_mouse.app.time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr("gaze_mouse.app.foreground_id", lambda: 7)
    monkeypatch.setattr(window.gestures, "update", lambda observation: [event])
    window.hide()
    window.input.clock = lambda: clock[0]
    window.input.arm(True)
    window.profile = SimpleNamespace(
        predict_unclipped=lambda features, *, face_center=None: (122, 122)
    )
    window.session_calibrated = True
    window.accessibility = FakeAccessibility()
    target = TargetCandidate("button", name, "Button", Rect(100, 100, 144, 144))
    window.target, window.target_gaze = target, (122, 122)
    window.gaze, window.gaze_timestamp = (122, 122), clock[0]
    window.candidates, window.candidates_at, window.candidates_window = [target], clock[0], 7

    window.on_observation(FrameObservation(clock[0], 1, (0.1,) * 8, 0.3))
    assert window.pending_click == PendingClick(target, event, clock[0], 7, window.gaze)
    assert window.input.backend.events == [("move", 122, 122)]

    window.service_tick(clock[0])
    assert window.pending_click.generation == 11
    clock[0] += 0.01
    window.accessibility.result = (11, [target], 7, "")
    window.service_tick(clock[0])
    assert window.pending_click is None
    assert window.input.backend.events == [
        ("move", 122, 122),
        ("move", 122, 122),
        (event.value, True),
        (event.value, False),
    ]


def test_click_waits_for_a_query_requested_after_user_gesture(window, monkeypatch):
    now, target = prepare_click(window, monkeypatch)
    window.accessibility.result = (10, [target], 7, "")
    window.service_tick(now)
    assert window.input.backend.events == []
    assert window.pending_click.generation == 11
    window.accessibility.result = (11, [target], 7, "")
    window.service_tick(now + 0.01)
    assert window.input.backend.events == [("move", 122, 122), ("left", True), ("left", False)]
    assert window.pending_click is None


def test_counts_a_jev_click_only_after_user_gesture_and_successful_recheck(window, monkeypatch):
    window.timer.stop()
    window.hide()
    now, target = prepare_click(window, monkeypatch)
    clock = [now]
    window.input.clock = lambda: clock[0]
    monkeypatch.setattr("gaze_mouse.app.time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(window.gestures, "update", lambda observation: [GestureEvent.LEFT])
    window.pending_click = None
    window.profile = SimpleNamespace(
        predict_unclipped=lambda features, *, face_center=None: (122, 122)
    )
    window.candidates_window, window.candidates, window.candidates_at = 7, [target], now
    window.resolver.pending = PendingSelection(42, window.gaze, (target,), now - 0.1)
    online_results = iter([(42, TargetDecision(target.id, 0.99, now), "")])
    window.online = SimpleNamespace(poll=lambda: next(online_results, None))
    meter = PerformanceRecorder(PerformanceBackend.PREVIEW, window.targeting, duration=1)
    window.input.performance = window.performance = meter
    meter.start(now)

    window.service_tick(now)
    assert window.target_click_path is ClickPath.JEV
    no_press = {"attempted": 0, "submitted": 0}
    assert meter.report(now)["button_down_by_click_path"]["jev"]["left"] == no_press
    clock[0] += 0.01
    window.on_observation(FrameObservation(clock[0], 1, (0.1,) * 8, 0.3))
    assert window.pending_click.path is ClickPath.JEV
    window.service_tick(clock[0])
    assert meter.report(clock[0])["button_down_by_click_path"]["jev"]["left"] == no_press

    clock[0] += 0.01
    window.accessibility.result = (11, [target], 7, "")
    window.service_tick(clock[0])
    report = meter.report(clock[0])
    assert report["button_down_by_click_path"]["jev"]["left"] == {"attempted": 1, "submitted": 1}
    assert report["button_down_by_click_path"]["local_uia"]["left"] == no_press
    assert window.target is None and window.target_click_path is ClickPath.LOCAL


@pytest.mark.parametrize("change", ["gaze", "geometry", "window", "tracking", "timeout", "error"])
def test_changed_or_expired_click_recheck_never_sends_input(window, monkeypatch, change):
    now, target = prepare_click(window, monkeypatch)
    window.service_tick(now)
    candidates, foreground, error = [target], 7, ""
    if change == "gaze":
        window.gaze = (200, 122)
    elif change == "geometry":
        candidates = [replace(target, rect=Rect(101, 100, 145, 144))]
    elif change == "window":
        foreground = 8
    elif change == "tracking":
        window.latest = FrameObservation(now, 0)
    elif change == "timeout":
        now += 0.31
    else:
        error = "UI unavailable"
    window.accessibility.result = (11, candidates, foreground, error)
    window.service_tick(now)
    assert window.input.backend.events == []
    assert window.pending_click is None


def test_old_online_response_does_not_cancel_newer_selection(window, monkeypatch):
    now, target = prepare_click(window, monkeypatch)
    window.pending_click = None
    pending = PendingSelection(42, window.gaze, (target,), now)
    window.resolver.pending = pending
    window.candidates_window = 7
    window.online = SimpleNamespace(poll=lambda: (41, TargetDecision(target.id, 0.99, now), ""))
    window.service_tick(now)
    assert window.resolver.pending is pending
    assert not window.zoom_pending
    assert window.input.backend.events == []
