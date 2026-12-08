import time

from PySide6.QtCore import Qt

from gaze_mouse.core import FrameObservation


def test_blocked_status_stays_inside_app(window, blocked_camera):
    window.start_camera()
    window.tick()
    assert window.status.text() == blocked_camera
    assert window.overlay.message == ""
    image = window.overlay.grab().toImage()
    assert image.pixelColor(image.width() // 2, image.height() - 40).alpha() == 0


def test_control_notice_disappears_when_paused_or_settings_open(window):
    window.latest = FrameObservation(time.monotonic(), 1, (0.1,) * 8)
    window.input.arm(True)
    window.message = "미리보기 제어 중"
    window.tick()
    assert window.overlay.message == window.message
    window.settings_open = True
    window.tick()
    assert window.overlay.message == ""
    window.settings_open = False
    window.pause()
    window.tick()
    assert window.overlay.message == ""
    assert "일시정지" in window.status.text()


def test_control_notice_does_not_cover_bottom_or_capture_input(window):
    overlay = window.overlay
    overlay.message = "Jev 대상 추천 · 클릭 제스처로 선택"
    image = overlay.grab().toImage()
    assert image.pixelColor(image.width() // 2, image.height() - 40).alpha() == 0
    assert image.pixelColor(30, 40).alpha() == 0
    area = overlay.screen().availableGeometry()
    center = area.center().x() - overlay.geometry().left()
    top = area.top() - overlay.geometry().top() + 22
    ratio = image.devicePixelRatio()
    assert image.pixelColor(int(center * ratio), int(top * ratio)).alpha() > 0
    assert overlay.windowFlags() & Qt.WindowType.WindowTransparentForInput
    assert overlay.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus
