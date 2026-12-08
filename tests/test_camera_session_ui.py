import gc
import time
import weakref

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent, QFontDatabase
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from gaze_mouse import app
from gaze_mouse.camera_protocol import ERRORS
from gaze_mouse.camera_session import CameraState
from gaze_mouse.core import FrameObservation


class Session:
    def __init__(
        self, camera=0, package=None, work=None, *, performance=None, policy_consent=False
    ):
        self.performance = performance
        self.policy_consent = policy_consent
        self.state = CameraState.PREPARING
        self.alive = True
        self.close_calls = 0
        self.abandon_calls = 0
        self.reply = None
        self.report = None
        self.retry_calls = 0
        self.preview_discards = 0

    def start(self):
        pass

    def close(self):
        self.close_calls += 1
        self.state = CameraState.STOPPING

    def abandon_cleanup(self):
        self.abandon_calls += 1
        self.close()

    def retry_cleanup(self):
        self.retry_calls += 1
        self.state = CameraState.STOPPING

    def diagnostics(self):
        return (
            self.report
            if self.report is not None
            else {
                "cleanup_owner_retained": self.reply
                == ("error", ERRORS["isolation_cleanup_failed"])
            }
        )

    def is_alive(self):
        return self.alive

    def poll(self):
        return self.reply

    def poll_preview(self):
        return None

    def discard_preview(self):
        self.preview_discards += 1


def enable_mock_capture(monkeypatch, tmp_path):
    # No gate in production is changed: only fake session factories can run in these tests.
    monkeypatch.setattr(app, "CAMERA_PRIVACY_BLOCK", "")
    model = tmp_path / "model.task"
    model.write_bytes(b"never inferred")
    monkeypatch.setattr(app, "model_path", lambda: model)
    sessions = []

    def factory(camera, package, work, *, performance=None, policy_consent=False):
        value = Session(
            camera, package, work, performance=performance, policy_consent=policy_consent
        )
        sessions.append(value)
        return value

    monkeypatch.setattr(app, "CameraSession", factory)
    return sessions


@pytest.mark.parametrize("approved", [True, False])
def test_first_use_consent_defaults_to_cancel_and_is_not_persisted(
    window, monkeypatch, tmp_path, approved
):
    sessions = enable_mock_capture(monkeypatch, tmp_path)
    dialogs = []

    def execute(dialog):
        dialogs.append(dialog)
        cancel, prepare = (
            next(button for button in dialog.buttons() if button.text() == label)
            for label in ("취소", "동의하고 준비")
        )
        assert dialog.defaultButton() is cancel and dialog.escapeButton() is cancel
        assert "통신 차단 규칙 4개" in dialog.informativeText()
        assert "기존 방화벽 규칙·전역 설정은 바꾸지 않습니다" in dialog.informativeText()
        assert (
            "관리자 권한 승인·실제 입력·Jev 전송 동의를 대신하지 않습니다"
            in dialog.informativeText()
        )
        assert "이번 앱 실행" in dialog.informativeText()
        (prepare if approved else cancel).click()
        return 0

    monkeypatch.setattr(QMessageBox, "exec", execute)
    window.start_camera()
    assert window.camera_isolation_consent is approved
    assert len(dialogs) == 1 and len(sessions) == int(approved)
    assert not (tmp_path / "settings.json").exists()
    if approved:
        assert sessions[0].policy_consent is True
        assert window.camera is sessions[0] and not window.control_button.isEnabled()
        assert window.state_badge.text() == "준비 중" and window.camera_button.text() == "준비 취소"
        sessions[0].alive = False
    else:
        assert window.camera is None and "취소" in window.message
    assert not window.input.active and not window.input.backend.events


def test_privacy_gate_never_prompts_or_constructs_session(window, monkeypatch):
    monkeypatch.setattr(app, "CAMERA_PRIVACY_BLOCK", ERRORS["privacy_blocked"])
    monkeypatch.setattr(app, "CameraSession", lambda *args: pytest.fail("No staging"))
    monkeypatch.setattr(
        QMessageBox, "exec", lambda *args: pytest.fail("No consent prompt while blocked")
    )
    window.start_camera()
    assert window.camera is None and window.camera_blocked
    assert not window.input.active


def test_consent_dialog_renders_and_enter_cancels_without_creating_session(
    window, monkeypatch, tmp_path
):
    sessions = enable_mock_capture(monkeypatch, tmp_path)

    def execute(dialog):
        dialog.show()
        QApplication.processEvents()
        assert dialog.width() <= dialog.screen().availableGeometry().width()
        assert dialog.height() <= dialog.screen().availableGeometry().height()
        assert dialog.grab().save(str(tmp_path / "camera-consent.png"))
        QTest.keyClick(dialog, Qt.Key.Key_Return)
        return 0

    font_id = QFontDatabase.addApplicationFont("C:/Windows/Fonts/malgun.ttf")
    assert font_id >= 0
    try:
        monkeypatch.setattr(QMessageBox, "exec", execute)
        window.start_camera()
        assert not window.camera_isolation_consent and not sessions
        assert window.camera is None and not window.input.active
    finally:
        QFontDatabase.removeApplicationFont(font_id)


def test_restart_waits_for_existing_owner_and_drops_stale_tracking(window, monkeypatch, tmp_path):
    sessions = enable_mock_capture(monkeypatch, tmp_path)
    window.camera_isolation_consent = True
    old = Session()
    old.state = CameraState.RUNNING
    window.camera = old
    window.latest = FrameObservation(time.monotonic(), 1, (0.1,) * 8)
    window.start_camera()
    assert old.close_calls == 1 and window.camera is old and window.camera_restart_pending
    assert window.latest is None and not sessions
    window.start_camera()
    assert not sessions  # repeated restart requests never create overlapping owners
    old.alive = False
    window.tick()
    assert len(sessions) == 1 and window.camera is sessions[0] and not window.camera_restart_pending
    assert window.camera_button.text() == "준비 취소"
    sessions[0].alive = False


def test_prepare_cancel_keeps_owner_until_cleanup_without_restart(window):
    old = Session()
    window.camera = old
    window.refresh_control_ui()
    window.camera_button.click()
    assert old.close_calls == 1 and window.camera is old and not window.camera_restart_pending
    assert not window.camera_button.isEnabled()
    old.alive = False
    window.tick()
    assert window.camera is None and not window.input.active
    assert window.camera_button.text() == "카메라 준비"


def test_cleanup_failure_blocks_queued_restart(window, monkeypatch):
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args))
    old = Session()
    old.alive = False
    old.reply = ("error", ERRORS["isolation_cleanup_failed"])
    window.camera = old
    window.camera_restart_pending = True
    monkeypatch.setattr(
        app, "CameraSession", lambda *args: pytest.fail("No restart after cleanup failure")
    )
    window.tick()
    assert window.camera_cleanup_failed and window.camera_blocked and window.camera is None
    owner = weakref.ref(old)
    del old
    gc.collect()
    assert owner() is not None
    assert not window.camera_restart_pending
    window.start_camera()
    assert window.message == ERRORS["isolation_cleanup_failed"]
    assert not window.camera_button.isEnabled() and not window.control_button.isEnabled()
    window.closeEvent(QCloseEvent())
    assert len(warnings) == 1 and window.camera_cleanup_warning_shown


def test_pending_cleanup_exposes_only_explicit_retry_and_hotkey_cannot_arm_old_gaze(
    window, monkeypatch
):
    monkeypatch.setattr(app, "CameraSession", lambda *a, **kw: pytest.fail("No new camera"))
    old = Session()
    old.state = CameraState.CLEANUP_PENDING
    window.camera = old
    window.camera_restart_pending = True
    window.latest = FrameObservation(time.monotonic(), 1, (0.1,) * 8)
    assert not window.valid_tracking()
    window.tick()
    assert window.camera is old and old.close_calls == old.retry_calls == 0
    assert not window.camera_restart_pending and not window.input.active
    assert window.camera_button.text() == "정리 다시 시도"
    assert window.camera_button.isEnabled() and window.control_button.isEnabled()
    assert window.control_button.text() == "정리 다시 시도" and window.control_button.isVisible()
    assert window.state_badge.text() == "정리 확인"
    assert "촬영은 재개하지 않습니다" in window.summary.text()
    assert "촬영은 재개하지 않습니다" in window.camera_button.accessibleDescription()
    assert all(not button.isEnabled() for button in window.calibration_buttons)
    window.start_camera()
    assert old.close_calls == old.retry_calls == 0
    window.toggle_control()
    assert not window.input.active and window.calibration is None
    window.control_button.click()
    assert old.retry_calls == 1 and old.close_calls == 0
    assert not window.camera_button.isEnabled()
    old.alive = False
    old.reply = ("error", ERRORS["camera_failed"])
    window.tick()


def test_confirmed_retry_cleanup_does_not_latch_false_failure_or_restart_from_stale_gaze(
    window, monkeypatch
):
    monkeypatch.setattr(app, "CameraSession", lambda *a, **kw: pytest.fail("No automatic restart"))
    old = Session()
    old.alive = False
    old.state = CameraState.FAILED
    old.reply = ("error", ERRORS["isolation_cleanup_failed"])
    old.report = {"cleanup_owner_retained": False}
    window.camera = old
    window.latest = FrameObservation(time.monotonic(), 1, (0.1,) * 8)
    window.tick()
    assert window.camera is None and window.retained_camera_sessions == []
    assert not window.camera_cleanup_failed and not window.input.active
    assert window.latest is window.gaze is window.gaze_timestamp is None
    assert "정리는 완료" in window.message
    assert window.camera_button.isEnabled()


def test_close_requests_disconnect_not_retry_for_a_pending_owner(window, monkeypatch):
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: None)
    old = Session()
    old.state = CameraState.CLEANUP_PENDING
    window.camera = old
    event = QCloseEvent()
    window.closeEvent(event)
    assert old.abandon_calls == 1 and old.retry_calls == 0
    assert not event.isAccepted() and window.closing
    old.alive = False
    old.reply = ("error", ERRORS["isolation_cleanup_failed"])
    window.tick()


@pytest.mark.parametrize("reply", [None, ("error", ERRORS["camera_failed"])])
def test_terminal_pending_owner_is_retained_even_without_a_cleanup_error_message(
    window, monkeypatch, reply
):
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: None)
    monkeypatch.setattr(app, "CameraSession", lambda *a, **kw: pytest.fail("No new helper"))
    old = Session()
    old.alive = False
    old.state = CameraState.CLEANUP_PENDING
    old.reply = reply
    old.report = {"cleanup_owner_retained": True}
    window.camera = old
    window.camera_restart_pending = True
    window.tick()
    assert window.camera is None and window.retained_camera_sessions == [old]
    assert window.camera_cleanup_failed and window.camera_blocked
    assert not window.camera_restart_pending and not window.camera_button.isEnabled()
    assert not window.input.active
    window.closeEvent(QCloseEvent())


@pytest.mark.parametrize("width,height", [(1024, 768), (1440, 900)])
def test_cleanup_pending_view_renders_keyboard_accessible_retry_without_clipped_label(
    window, tmp_path, width, height
):
    old = Session()
    old.state = CameraState.CLEANUP_PENDING
    window.camera = old
    font_id = QFontDatabase.addApplicationFont("C:/Windows/Fonts/malgun.ttf")
    assert font_id >= 0
    try:
        window.resize(width, height)
        window.tick()
        window.control_button.setFocus()
        QApplication.processEvents()
        button = window.control_button
        assert button.isVisible() and button.hasFocus() and button.height() >= 44
        assert button.width() >= button.fontMetrics().horizontalAdvance(button.text()) + 24
        assert window.rect().contains(button.mapTo(window, button.rect().center()))
        assert window.grab().save(str(tmp_path / f"cleanup-pending-{width}.png"))
    finally:
        old.alive = False
        old.reply = ("error", ERRORS["camera_failed"])
        window.tick()
        QFontDatabase.removeApplicationFont(font_id)


def test_manual_restart_retains_terminal_cleanup_owner_and_never_starts_a_new_session(
    window, monkeypatch
):
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: None)
    monkeypatch.setattr(app, "CameraSession", lambda *args: pytest.fail("No restart"))
    old = Session()
    old.alive = False
    old.reply = ("error", ERRORS["isolation_cleanup_failed"])
    window.camera = old
    owner = weakref.ref(old)
    window.start_camera()
    del old
    gc.collect()
    assert owner() is not None and window.retained_camera_sessions == [owner()]
    assert window.camera is None and window.camera_cleanup_failed and window.camera_blocked
    assert not window.input.active and not window.camera_button.isEnabled()
    window.closeEvent(QCloseEvent())


def test_close_is_nonblocking_and_timer_finishes_only_after_owner_stops(window):
    old = Session()
    window.camera = old
    event = QCloseEvent()
    window.closeEvent(event)
    assert not event.isAccepted() and window.closing and window.timer.isActive()
    assert window.camera is old and old.close_calls == 1
    assert not window.input.active and window.input.stopped.is_set()
    assert not window.camera_button.isEnabled()
    old.alive = False
    window.tick()
    assert window.camera is None and not window.timer.isActive()


def test_close_cleanup_warning_cannot_reenter_from_poll_timer(window, monkeypatch):
    old = Session()
    old.alive = False
    old.reply = ("error", ERRORS["isolation_cleanup_failed"])
    window.camera = old
    warnings = []

    def warning(*args):
        warnings.append(args)
        assert window.camera is None and not window.timer.isActive()
        assert "CameraState" in args[2] and "camera-isolation" in args[2]

    monkeypatch.setattr(QMessageBox, "warning", warning)
    event = QCloseEvent()
    window.closeEvent(event)
    assert event.isAccepted() and len(warnings) == 1
    assert window.retained_camera_sessions == [old]


def test_already_finished_cleanup_failure_is_still_reported_on_close(window, monkeypatch):
    window.camera_cleanup_failed = True
    warnings = []

    def warning(*args):
        warnings.append(args)
        assert window.camera_cleanup_warning_shown and not window.timer.isActive()

    monkeypatch.setattr(QMessageBox, "warning", warning)
    window.closeEvent(QCloseEvent())
    window.closeEvent(QCloseEvent())
    assert len(warnings) == 1


def test_closing_during_consent_never_creates_owner(window, monkeypatch, tmp_path):
    sessions = enable_mock_capture(monkeypatch, tmp_path)

    def execute(dialog):
        window.close()
        next(button for button in dialog.buttons() if button.text() == "동의하고 준비").click()
        return 0

    monkeypatch.setattr(QMessageBox, "exec", execute)
    window.start_camera()
    assert window.closing and not sessions and not window.camera_isolation_consent
