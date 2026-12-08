"""Standalone camera entry point: no Qt, credentials, UI Automation, or Jev client."""

import argparse
import ctypes
import json
import os
import sys
import threading
import time

from .camera_preview import encode_preview
from .camera_protocol import PREVIEW_ACK, PREVIEW_REQUEST, encode_message
from .windows_isolation import AppContainerPolicy, DeviceAccess, IsolationError


def startup_stage(stage):
    if "--startup-timing" in sys.argv:
        print(f"GAZE_STARTUP {stage} {time.monotonic():.6f}", file=sys.stderr, flush=True)


def parent_pipe_probe(preview_request=None):
    import msvcrt
    from ctypes import wintypes

    stdin = sys.stdin.fileno()
    handle = msvcrt.get_osfhandle(stdin)
    peek = ctypes.WinDLL("kernel32", use_last_error=True).PeekNamedPipe
    peek.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
        ctypes.POINTER(wintypes.DWORD),
    ]
    peek.restype = wintypes.BOOL

    def stop_requested():
        available = wintypes.DWORD()
        if not peek(handle, None, 0, None, ctypes.byref(available), None):
            return True
        if not available.value:
            return False
        if preview_request is not None and available.value == 1:
            try:
                if os.read(stdin, 1) == PREVIEW_REQUEST:
                    preview_request.set()
                    return False
            except OSError:
                pass
        return True

    return stop_requested


def watch_parent(stop, probe=None):
    probe = parent_pipe_probe() if probe is None else probe
    # Before the parent requests a preview, peeking does not perform a CRT read.
    while not stop.is_set():
        if probe():
            stop.set()
            break
        stop.wait(0.05)


class PipeMailbox:
    def __init__(self):
        self._lock = threading.Lock()

    def put_nowait(self, message):
        kind, value = message
        if kind == "error":
            from .tracking import CAMERA_PRIVACY_BLOCK

            value = "privacy_blocked" if value == CAMERA_PRIVACY_BLOCK else "camera_failed"
        if kind == "preview_ack":
            encoded = PREVIEW_ACK
        else:
            encoded = encode_preview(value) if kind == "preview" else encode_message(kind, value)
        with self._lock:
            sys.stdout.buffer.write(encoded)
            sys.stdout.buffer.flush()


def synthetic_check(model, mailbox, stop, *, isolation=None):
    if stop.is_set():
        startup_stage("cancelled_before_import")
        return
    if not isinstance(isolation, AppContainerPolicy):
        raise IsolationError("synthetic_requires_appcontainer")
    isolation.verify_current_process()
    startup_stage("imports_begin")
    import mediapipe as mp
    import numpy as np

    from .tracking import extract_observation

    startup_stage("imports_ready")
    if stop.is_set():
        startup_stage("cancelled_before_detector")
        return
    options = mp.tasks.vision.FaceLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_path=model)
    )
    startup_stage("detector_begin")
    with mp.tasks.vision.FaceLandmarker.create_from_options(options) as detector:
        startup_stage("detector_ready")
        blank = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.zeros((256, 256, 3), np.uint8))
        for _ in range(3):
            if stop.is_set():
                break
            result = detector.detect(blank)
            mailbox.put_nowait(
                ("observation", extract_observation(result, 256, 256, time.monotonic()))
            )
            stop.wait(0.03)
    # Keep the worker alive until the parent acknowledges by closing stdin.
    stop.wait(10)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--camera", type=int, choices=range(11), required=True)
    parser.add_argument("--model", required=True)
    preview = parser.add_mutually_exclusive_group()
    preview.add_argument(
        "--local-preview", action="store_true", help="Bounded local JPEG preview only"
    )
    preview.add_argument(
        "--preview-on-request", action="store_true", help="Produce JPEGs only on local request"
    )
    purpose = parser.add_mutually_exclusive_group()
    purpose.add_argument(
        "--synthetic", action="store_true", help="Blank images only, never capture"
    )
    purpose.add_argument(
        "--device-check", action="store_true", help="Isolated OpenCV metadata only"
    )
    parser.add_argument("--profile-sid", help="Prepared AppContainer identity for native checks")
    parser.add_argument(
        "--isolation-device", choices=[item.value for item in DeviceAccess], default="webcam"
    )
    parser.add_argument(
        "--startup-timing", action="store_true", help="Local diagnostic timing only"
    )
    args = parser.parse_args()
    if (args.local_preview or args.preview_on_request) and (args.synthetic or args.device_check):
        parser.error("Local preview requires the isolated capture path")
    if args.device_check and (not args.profile_sid or args.isolation_device != "webcam"):
        parser.error("--device-check requires --profile-sid and webcam-only isolation")
    if not args.profile_sid and args.isolation_device != "webcam":
        parser.error("--isolation-device requires a prepared --profile-sid")
    startup_stage("main_ready")
    stop = threading.Event()
    preview_request = threading.Event() if args.preview_on_request else None
    probe = (
        parent_pipe_probe(preview_request) if preview_request is not None else parent_pipe_probe()
    )
    if args.synthetic and probe():
        startup_stage("cancelled_before_import")
        startup_stage("worker_exit")
        return

    threading.Thread(
        target=watch_parent, args=(stop, probe), daemon=True, name="camera-parent-watch"
    ).start()
    mailbox = PipeMailbox()
    try:
        isolation = (
            AppContainerPolicy(args.profile_sid, DeviceAccess(args.isolation_device))
            if args.profile_sid
            else None
        )
        if args.device_check:
            from .camera_device_check import inspect_device

            print(json.dumps(inspect_device(args.camera, args.profile_sid, stop)), flush=True)
        elif args.synthetic:
            synthetic_check(args.model, mailbox, stop, isolation=isolation)
        else:
            from .tracking import camera_process

            camera_process(
                args.camera,
                args.model,
                mailbox,
                stop,
                isolation=isolation,
                preview=args.local_preview or args.preview_on_request,
                preview_request=preview_request,
            )
    except OSError, ValueError, RuntimeError:
        if not stop.is_set():
            mailbox.put_nowait(("error", "camera_failed"))
    finally:
        startup_stage("worker_exit")


if __name__ == "__main__":
    main()
