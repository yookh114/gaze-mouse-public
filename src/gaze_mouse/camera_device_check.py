"""Bounded OpenCV-only device diagnostic; no frames leave this process."""

import threading
import time

from .windows_isolation import AppContainerPolicy, DeviceAccess


def inspect_device(camera: int, sid: str, stop: threading.Event) -> dict:
    if type(camera) is not int or not 0 <= camera <= 10:
        raise ValueError("invalid_camera")
    AppContainerPolicy(sid, DeviceAccess.WEBCAM).verify_current_process()
    return _capture_metadata(camera, stop, isolated=True, seconds=7)


def inspect_desktop_device(camera: int, stop: threading.Event) -> dict:
    """Explicit desktop comparison only; the parent enforces a five-second Job limit."""
    if type(camera) is not int or not 0 <= camera <= 10:
        raise ValueError("invalid_camera")
    return _capture_metadata(camera, stop, isolated=False, seconds=2)


def _capture_metadata(camera, stop, *, isolated, seconds):
    report = {
        "check_kind": "isolated-camera-device" if isolated else "desktop-camera-device",
        "appcontainer_token_verified": isolated,
        "camera_opened": False,
        "frames_received": 0,
        "resolution": None,
        "backend": None,
        "backends_attempted": [],
        "mediapipe_inference_requested": False,
        "network_probe_requested": False,
        "real_input_sent": False,
    }
    if stop.is_set():
        report["failure_stage"] = "cancelled"
        return report
    import cv2

    if stop.is_set():
        report["failure_stage"] = "cancelled"
        return report
    # The parent Job deadline includes imports and native device initialization.
    deadline = time.monotonic() + seconds
    for name, backend in (("MSMF", cv2.CAP_MSMF), ("DSHOW", cv2.CAP_DSHOW)):
        if stop.is_set() or time.monotonic() >= deadline:
            report["failure_stage"] = "cancelled" if stop.is_set() else "camera_open"
            return report
        report["backends_attempted"].append(name)
        capture = cv2.VideoCapture(camera, backend)
        try:
            if not capture.isOpened():
                continue
            report["camera_opened"] = True
            report["backend"] = name
            capture.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
            capture.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
            capture.set(cv2.CAP_PROP_FPS, 30)
            while not stop.is_set() and time.monotonic() < deadline:
                valid, frame = capture.read()
                if not valid or frame is None:
                    report["failure_stage"] = "camera_read"
                    break
                height, width = frame.shape[:2]
                report["frames_received"] += 1
                report["resolution"] = [int(width), int(height)]
                del frame
            if stop.is_set():
                report["failure_stage"] = "cancelled"
            elif not report["frames_received"]:
                report["failure_stage"] = "camera_read"
            return report
        finally:
            capture.release()
    report["failure_stage"] = "camera_open"
    return report
