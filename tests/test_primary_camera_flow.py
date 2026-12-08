"""The primary action must prepare the camera before asking for calibration."""

import time
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QMessageBox

from gaze_mouse import app
from gaze_mouse.camera_session import CameraState
from gaze_mouse.core import FrameObservation


@pytest.mark.parametrize("approved", [False, True])
def test_primary_button_prepares_camera_via_existing_explicit_consent(
    window, tmp_path, monkeypatch, approved
):
    from test_camera_session_ui import enable_mock_capture

    sessions = enable_mock_capture(monkeypatch, tmp_path)
    prompts = []

    def choose(dialog):
        prompts.append(dialog.text())
        button = next(
            item
            for item in dialog.buttons()
            if item.text() == ("동의하고 준비" if approved else "취소")
        )
        button.click()

    monkeypatch.setattr(QMessageBox, "exec", choose)
    window.refresh_control_ui()
    assert window.control_button.text() == window.camera_button.text() == "카메라 준비"
    assert "동의창" in window.control_button.accessibleDescription()
    window.control_button.click()
    assert len(prompts) == 1 and len(sessions) == int(approved)
    assert window.camera_isolation_consent is approved
    assert window.calibration is None and not window.input.active
    if approved:
        assert window.camera is sessions[0] and window.camera.state is CameraState.PREPARING
        assert not window.control_button.isEnabled()
        assert window.control_button.text() == "카메라 준비 대기"
        sessions[0].alive = False
    else:
        assert window.camera is None and window.control_button.text() == "카메라 준비"
        assert "취소" in window.message
    assert not window.input.backend.events


def test_primary_button_starts_calibration_only_after_fresh_camera_observation(window, monkeypatch):
    from test_camera_session_ui import Session

    session = Session()
    session.state = CameraState.RUNNING
    window.camera = session
    window.latest = FrameObservation(time.monotonic(), 1, (0.1,) * 8, 0.3)
    monkeypatch.setattr(window, "start_camera", lambda: pytest.fail("No duplicate camera"))
    window.refresh_control_ui()
    assert window.control_button.text() == "제어 시작 · 18점 보정"
    window.control_button.click()
    assert window.calibration is not None and window.control_button.text() == "보정 취소"
    assert not window.input.active and not window.input.backend.events
    session.alive = False


def test_f9_or_face_toggle_without_camera_cannot_open_policy_consent(window, monkeypatch):
    monkeypatch.setattr(window, "start_camera", lambda: pytest.fail("No implicit camera consent"))
    monkeypatch.setattr(app, "CameraSession", lambda *a, **kw: pytest.fail("No camera session"))
    window.toggle_control()
    assert window.camera is None and window.calibration is None
    assert not window.camera_isolation_consent and not window.input.active


def test_primary_pause_still_wins_over_camera_preparation(window, monkeypatch):
    monkeypatch.setattr(window, "start_camera", lambda: pytest.fail("No camera during pause"))
    window.input.arm(True)
    window.refresh_control_ui()
    assert window.control_button.text() == "일시정지"
    assert "동의창" not in window.control_button.accessibleDescription()
    window.control_button.click()
    assert not window.input.active and window.camera is None
    assert window.control_button.text() == "카메라 준비"


def test_connected_camera_without_face_keeps_preview_and_explains_why_start_is_unavailable(window):
    from test_camera_session_ui import Session

    session = Session()
    session.state = CameraState.RUNNING
    window.camera = session
    window.camera_preview.show()
    window.latest = FrameObservation(time.monotonic(), 0)
    window.refresh_control_ui()
    assert window.control_button.text() == "얼굴 감지 대기"
    assert not window.control_button.isEnabled()
    window.control_button.click()
    assert window.camera_preview.isVisible() and window.calibration is None
    assert not window.input.active and not window.input.backend.events
    session.alive = False


def test_control_start_discards_prior_eye_test_clicks_but_keeps_mouth_toggle_latched(window):
    now = time.monotonic()
    window.profile = SimpleNamespace()
    window.session_calibrated = True
    window.latest = FrameObservation(now, 1, (0.1,) * 8)
    window.gestures.first_blink = window.gestures.closed_at = now - 0.1
    window.gestures.wink_started = now - 0.1
    window.gestures.mouth_at = now - 1
    window.gestures.mouth_latched = True
    window.gestures.lock_until = now + 0.6
    window.toggle_control()
    assert window.input.active
    assert (
        window.gestures.first_blink,
        window.gestures.closed_at,
        window.gestures.wink_started,
    ) == (None, None, None)
    assert (
        window.gestures.mouth_at,
        window.gestures.mouth_latched,
        window.gestures.lock_until,
    ) == (now - 1, True, now + 0.6)
    assert not window.input.backend.events


def test_completed_calibration_clears_the_previous_profile_cursor_position(window):
    profile = SimpleNamespace(
        save=lambda path: None,
        eye_threshold=0.19,
        predict_unclipped=lambda features, *, face_center=None: (120, 180),
        validation_median_px=12,
        validation_max_px=30,
    )
    window.calibration = SimpleNamespace(finish=lambda: profile)
    window.calibration_notice = "보정 실패: 이전 시도"
    window.gaze = window.overlay.point = window.anchor = (120, 180)
    window.gaze_timestamp = time.monotonic()
    window.finish_calibration()
    assert window.profile is profile
    assert (window.gaze, window.gaze_timestamp, window.overlay.point, window.anchor) == (
        None,
        None,
        None,
        None,
    )
    assert not window.input.active and not window.input.backend.events
    window.on_observation(FrameObservation(time.monotonic(), 1, (0.1,) * 8, 0.3))
    window.tick()
    assert window.calibration_notice is None
    assert window.overlay.point is not None and "보정 저장 완료" in window.summary.text()
    assert "중앙 12px" in window.summary.text() and "최대 30px" in window.summary.text()
    assert "실사용 오차는 별도 확인" in window.summary.text()
    assert not window.input.active and not window.input.backend.events


def test_unreliable_manual_calibration_keeps_saved_profile_and_input_paused(window):
    import numpy as np

    from gaze_mouse.calibration import CalibrationProfile
    from gaze_mouse.session import CalibrationKind, CalibrationSession

    axes = np.array([(x, y) for y in (-1, 0, 1) for x in (-1, 0, 1)], dtype=float)
    features = np.zeros((90, 8))
    features[:, :2] = features[:, 2:4] = np.repeat(axes, 10, axis=0)
    targets = np.repeat(axes * [730, 410] + [960, 540], 10, axis=0)
    previous = CalibrationProfile.fit(features, targets, 0, 1920, 1080)
    previous.save(window.profile_path)
    original = window.profile_path.read_bytes()
    window.profile = previous
    window.session_calibrated = True
    session = CalibrationSession(1920, 1080, 0, kind=CalibrationKind.MANUAL)
    session.features = features.tolist()
    bad_targets = targets.copy()
    bad_targets[40:50] += [900, 500]
    session.labels = bad_targets.tolist()
    session.open_eyes = [0.3] * len(features)
    session.index = len(session.targets)
    window.calibration = session

    window.finish_calibration()

    assert window.profile is previous
    assert window.profile_path.read_bytes() == original
    assert "보정 실패" in window.calibration_notice
    assert not window.input.active and not window.input.backend.events


@pytest.mark.parametrize("failure_stage", ["quality", "save"])
@pytest.mark.parametrize("width", [380, 900])
def test_calibration_failure_survives_valid_lost_and_recovered_tracking(
    window, monkeypatch, failure_stage, width, tmp_path, request
):
    from PySide6.QtGui import QFontDatabase
    from PySide6.QtWidgets import QApplication

    font_id = QFontDatabase.addApplicationFont("C:/Windows/Fonts/malgun.ttf")
    assert font_id >= 0
    request.addfinalizer(lambda: QFontDatabase.removeApplicationFont(font_id))
    window.resize(width, 650)
    clock = [10.0]
    monkeypatch.setattr(app, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    window.input.clock = lambda: clock[0]
    window.profile_path.parent.mkdir(parents=True, exist_ok=True)
    window.profile_path.write_bytes(b"preserved prior calibration")
    reason = "보정 지점이 불안정합니다" if failure_stage == "quality" else "설정 폴더 쓰기 실패"

    def fail(*args):
        raise (ValueError if failure_stage == "quality" else OSError)(reason)

    profile = SimpleNamespace(save=fail)
    window.calibration = SimpleNamespace(
        finish=fail if failure_stage == "quality" else lambda: profile
    )
    window.finish_calibration()
    for confidence in (1, 0, 1):
        clock[0] += 0.1
        window.on_observation(FrameObservation(clock[0], confidence, (0.1,) * 8, 0.3))
        window.tick()
        assert all(
            reason in text
            for text in (
                window.summary.text(),
                window.summary.accessibleDescription(),
                window.status.text(),
            )
        )
    assert (window.state_badge.text(), window.state_badge.property("tone")) == (
        "보정 확인",
        "warning",
    )
    assert window.profile is None and window.overlay.point is None
    assert window.profile_path.read_bytes() == b"preserved prior calibration"
    assert not window.input.active and not window.input.backend.events
    QApplication.processEvents()
    assert window.summary.height() >= window.summary.heightForWidth(window.summary.width())
    assert window.rect().contains(
        window.control_button.mapTo(window, window.control_button.rect().bottomRight())
    )
    assert window.grab().save(str(tmp_path / f"calibration-{failure_stage}-{width}.png"))


def test_new_assisted_calibration_clears_the_previous_failure(window):
    window.calibration_notice = "보정 실패: 이전 시도"
    window.settings.calibration_assist = True
    window.latest = FrameObservation(time.monotonic(), 1, (0.1,) * 8, 0.3)
    window.begin_calibration()
    assert window.calibration_notice is None and window.calibration.assist
    assert window.overlay.calibration is window.calibration
    assert not window.input.active and not window.input.backend.events


@pytest.mark.parametrize("action", ["cancel", "f9", "stop_camera"])
def test_cancelled_calibration_remains_distinct_from_failure_and_is_not_saved(window, action):
    window.latest = FrameObservation(time.monotonic(), 1, (0.1,) * 8, 0.3)
    window.begin_calibration()
    if action == "cancel":
        window.toggle_control()
    elif action == "f9":
        window.input.hotkey = "paused"
        window.tick()
    else:
        window.stop_camera()
    window.on_observation(FrameObservation(time.monotonic(), 1, (0.1,) * 8, 0.3))
    window.tick()
    assert "보정 취소" in window.summary.text() and "보정 실패" not in window.summary.text()
    assert window.calibration is None and window.overlay.calibration is None
    assert not window.profile_path.exists()
    assert not window.input.active and not window.input.backend.events
