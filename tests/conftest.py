import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication

from gaze_mouse.app import MainWindow
from gaze_mouse.camera_protocol import ERRORS
from gaze_mouse.widgets import apply_theme


@pytest.fixture
def preview_frame():
    import cv2
    import numpy as np

    from gaze_mouse.camera_preview import CameraPreviewFrame

    ok, jpeg = cv2.imencode(".jpg", np.zeros((180, 320, 3), np.uint8))
    assert ok
    return CameraPreviewFrame(10, 320, 180, jpeg.tobytes(), 1, 0.3, 0.1)


@pytest.fixture
def blocked_camera(monkeypatch):
    """Explicit closed-gate model; production defaults are enabled for experiments."""
    message = ERRORS["privacy_blocked"]
    monkeypatch.setattr("gaze_mouse.app.CAMERA_PRIVACY_BLOCK", message)
    monkeypatch.setattr("gaze_mouse.tracking.CAMERA_PRIVACY_BLOCK", message)
    return message


@pytest.fixture
def window(tmp_path):
    app = QApplication.instance() or QApplication([])
    apply_theme(app)
    widget = MainWindow(preview=True, no_camera=True, data_dir=tmp_path)
    widget.show()
    app.processEvents()
    yield widget
    widget.close()
    app.processEvents()
