"""Run the real producer loop with a fake device/MediaPipe and synthetic pixels only."""

import sys
import threading
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from gaze_mouse import tracking
from gaze_mouse.windows_isolation import AppContainerPolicy, DeviceAccess


@pytest.mark.parametrize(
    "preview,encoder_failed,on_demand",
    [
        (False, False, False),
        (True, False, False),
        (True, True, False),
        (True, False, True),
        (True, True, True),
    ],
)
def test_preview_uses_same_capture_and_never_displaces_gaze_observations(
    monkeypatch, preview, encoder_failed, on_demand
):
    from test_tracking import face_result

    stop, events, now = threading.Event(), [], [10.0]
    messages = []
    request = threading.Event() if on_demand else None
    encodes = []
    original_preview = tracking.make_preview

    def make_preview(*args):
        encodes.append(now[0])
        return original_preview(*args)

    monkeypatch.setattr(tracking, "make_preview", make_preview)
    capture = SimpleNamespace(
        isOpened=lambda: True,
        set=lambda *args: True,
        read=lambda: (True, np.zeros((720, 1280, 3), np.uint8)),
        release=lambda: events.append("released"),
    )
    monkeypatch.setattr(cv2, "VideoCapture", lambda *args: events.append("one-camera") or capture)
    if encoder_failed:

        def reject(*args, **kwargs):
            raise cv2.error("synthetic preview encoder unavailable")

        monkeypatch.setattr(cv2, "imencode", reject)
    monkeypatch.setattr(tracking, "time", SimpleNamespace(monotonic=lambda: now[0]))
    monkeypatch.setattr(
        AppContainerPolicy, "verify_current_process", lambda self: events.append("token-verified")
    )

    class Image:
        def __init__(self, *, image_format, data):
            self.data = data
            self.height, self.width = data.shape[:2]
            self.data.flags.writeable = False

        def numpy_view(self):
            return self.data

    class Detector:
        count = 0

        def __init__(self, options):
            self.options = options

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def detect_async(self, image, timestamp):
            if request is not None and self.count == 3:
                request.set()
            self.options.result_callback(face_result(), image, timestamp)
            self.count += 1
            now[0] += 0.051
            if self.count == 4:
                stop.set()

    def options(**kwargs):
        return SimpleNamespace(**kwargs)

    fake = SimpleNamespace(
        Image=Image,
        ImageFormat=SimpleNamespace(SRGB="rgb"),
        tasks=SimpleNamespace(
            BaseOptions=options,
            vision=SimpleNamespace(
                FaceLandmarkerOptions=options,
                RunningMode=SimpleNamespace(LIVE_STREAM="live"),
                FaceLandmarker=SimpleNamespace(create_from_options=Detector),
            ),
        ),
    )
    monkeypatch.setitem(sys.modules, "mediapipe", fake)
    mailbox = SimpleNamespace(put_nowait=messages.append)
    policy = AppContainerPolicy("S-1-15-2-123", DeviceAccess.WEBCAM)
    tracking.camera_process(
        0, "unused", mailbox, stop, isolation=policy, preview=preview, preview_request=request
    )
    observations = [value for kind, value in messages if kind == "observation"]
    frames = [value for kind, value in messages if kind == "preview"]
    assert events == ["token-verified", "one-camera", "released"]
    assert len(observations) == 4 and all(value.confidence == 1 for value in observations)
    assert [value.pipeline.completed for value in observations] == [1, 2, 3, 4]
    assert [value.pipeline.offered for value in observations] == [1, 2, 3, 4]
    assert all(value.pipeline.callback_at >= value.timestamp for value in observations)
    if preview and not encoder_failed:
        indices = (3,) if on_demand else (0, 3)
        assert [value.timestamp for value in frames] == [observations[i].timestamp for i in indices]
        assert messages[0][0] == "observation"  # Gaze reaches the pipe before preview encoding.
    else:
        assert frames == []
    assert [kind for kind, _ in messages].count("preview_ack") == int(on_demand)
    assert len(encodes) == (1 if on_demand else 2 if preview else 0)
