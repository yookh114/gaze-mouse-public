import time
from dataclasses import replace

import cv2
import numpy as np
import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from gaze_mouse.camera_preview import CameraPreviewFrame
from gaze_mouse.camera_preview_ui import CameraPreviewWindow
from gaze_mouse.core import FrameObservation
from gaze_mouse.widgets import apply_theme


@pytest.fixture
def viewer():
    app = QApplication.instance() or QApplication([])
    apply_theme(app)
    font_id = QFontDatabase.addApplicationFont("C:/Windows/Fonts/malgun.ttf")
    assert font_id >= 0
    now = [100.0]
    widget = CameraPreviewWindow(clock=lambda: now[0])
    widget.show()
    app.processEvents()
    yield widget, now
    widget.close()
    app.processEvents()
    QFontDatabase.removeApplicationFont(font_id)


def frame(timestamp=100):
    rgb = np.zeros((180, 320, 3), np.uint8)
    rgb[:, :160] = [10, 40, 220]
    ok, jpeg = cv2.imencode(".jpg", rgb)
    assert ok
    return CameraPreviewFrame(timestamp, 320, 180, jpeg.tobytes(), 1, 0.1, 0.3)


def test_video_is_mirrored_but_eye_labels_stay_anatomical_and_no_capture_starts(viewer):
    widget, _ = viewer
    widget.set_frame(frame())
    assert not widget.video.pixmap().isNull()
    assert (widget.left_eye.text(), widget.right_eye.text()) == ("왼쪽 눈 · 감김", "오른쪽 눈 · 뜸")
    assert "양쪽 눈 인식" in widget.status.text()
    # The encoded BGR red block starts on the left; the user's mirrored view puts it right.
    assert widget._image.pixelColor(300, 90).red() > 150
    assert widget._image.pixelColor(20, 90).red() < 30


def test_lost_eyes_keep_camera_image_but_never_claim_success(viewer):
    widget, _ = viewer
    widget.set_frame(replace(frame(), confidence=0, left_eye_open=None, right_eye_open=None))
    assert not widget.video.pixmap().isNull()
    assert "눈 인식 대기" in widget.status.text()
    assert widget.left_eye.text() == "왼쪽 눈 · 인식 대기"
    assert widget.right_eye.text() == "오른쪽 눈 · 인식 대기"


def test_stale_or_hidden_preview_clears_image_and_eye_state(viewer):
    widget, now = viewer
    widget.set_frame(frame())
    now[0] += 1.01
    widget.expire()
    assert widget._image.isNull() and widget.video.pixmap().isNull()
    assert "수신 지연" in widget.status.text()
    widget.set_frame(frame(now[0]))
    widget.hide()
    assert widget._image.isNull() and widget.video.pixmap().isNull()
    assert not widget.timer.isActive()
    widget.show()
    assert widget.timer.isActive() and widget._image.isNull()


def test_preview_eye_threshold_comes_from_current_calibration(viewer):
    widget, _ = viewer
    widget.set_frame(frame(), eye_threshold=0.08)
    assert widget.left_eye.text() == "왼쪽 눈 · 뜸"
    widget.set_frame(frame(), eye_threshold=0.4)
    assert (
        widget.left_eye.text()
        == widget.right_eye.text().replace("오른쪽", "왼쪽")
        == "왼쪽 눈 · 감김"
    )


def test_connected_session_that_never_delivers_video_does_not_wait_silently(viewer):
    widget, now = viewer
    widget.await_frame()
    now[0] += 2.01
    widget.expire()
    assert widget._image.isNull() and "수신 지연" in widget.status.text()
    widget.await_frame()
    assert "수신 지연" in widget.status.text()  # Do not overwrite failure with a new spinner.


def test_stop_and_hide_are_distinct_explicit_actions(viewer):
    widget, _ = viewer
    stops = []
    widget.stop_requested.connect(lambda: stops.append(True))
    QTest.mouseClick(widget.stop_button, Qt.MouseButton.LeftButton)
    assert stops == [True] and widget.isVisible()
    QTest.mouseClick(widget.hide_button, Qt.MouseButton.LeftButton)
    assert stops == [True] and not widget.isVisible()


@pytest.mark.parametrize("size", [(375, 420), (520, 440)])
def test_preview_controls_fit_and_are_keyboard_accessible(viewer, tmp_path, size):
    widget, _ = viewer
    widget.resize(*size)
    widget.set_frame(frame())
    QApplication.processEvents()
    assert (widget.width(), widget.height()) == size
    assert widget.rect().contains(widget.hide_button.geometry())
    assert widget.rect().contains(widget.stop_button.geometry())
    assert widget.hide_button.height() >= 44 and widget.stop_button.height() >= 44
    assert widget.details_scroll.horizontalScrollBar().maximum() == 0
    widget.details_scroll.ensureWidgetVisible(widget.distance_guide)
    QApplication.processEvents()
    assert (
        widget.details_scroll.viewport()
        .rect()
        .intersects(
            widget.distance_guide.rect().translated(
                widget.distance_guide.mapTo(
                    widget.details_scroll.viewport(), widget.distance_guide.rect().topLeft()
                )
            )
        )
    )
    widget.hide_button.setFocus()
    assert widget.hide_button.hasFocus()
    assert widget.grab().save(str(tmp_path / f"camera-preview-{size[0]}.png"))


def test_viewer_opening_pauses_input_and_face_gestures_cannot_resume_it(window):
    from test_camera_session_ui import Session

    session = Session()
    window.camera = session
    window.input.arm(True)
    window.open_camera_preview()
    assert window.camera_preview.isVisible() and not window.input.active
    window.toggle_control()
    assert not window.input.active and "눈 인식 확인 중" in window.message
    assert not window.input.backend.events
    window.camera_preview.hide()
    assert session.preview_discards == 1 and session.close_calls == 0
    window.stop_camera()
    assert session.close_calls == 1 and not window.camera_restart_pending
    session.alive = False


def test_eye_test_observations_cannot_build_a_click_candidate_for_later_control(window):
    window.gestures.first_blink = time.monotonic()
    window.gestures.closed_at = time.monotonic()
    window.gestures.wink_started = time.monotonic()
    window.input.arm(True)
    window.camera_preview.show()
    observation = FrameObservation(time.monotonic(), 1, (0.1,) * 8, 0.01, 0, 0.01, 0.3)
    window.on_observation(observation)
    assert (
        window.gestures.first_blink,
        window.gestures.closed_at,
        window.gestures.wink_started,
    ) == (None, None, None)
    assert window.latest is observation and not window.input.active
    assert not window.input.backend.events and window.overlay.point is None
