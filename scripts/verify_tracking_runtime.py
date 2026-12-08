"""Pinned native diagnostics; default is synthetic, never a privacy certification."""

import argparse
import ctypes
import hashlib
import json
import re
import statistics
import sys
import threading
import time
from importlib.metadata import distribution, version
from pathlib import Path

from gaze_mouse.windows_isolation import AppContainerPolicy, DeviceAccess


def model_path() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "models/face_landmarker.task"
    return Path(__file__).resolve().parents[1] / "models/face_landmarker.task"


def native_library_path() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys._MEIPASS) / "mediapipe/tasks/c/libmediapipe.dll"
    return Path(distribution("mediapipe").locate_file("mediapipe/tasks/c/libmediapipe.dll"))


def check_native_identity(path: Path, expected: str) -> None:
    if any(item.is_symlink() or item.is_junction() for item in (path, *path.parents)):
        raise RuntimeError("linked_native_runtime")
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise RuntimeError("native_runtime_hash_mismatch")


def check_loaded_native(handle: int, path: Path, expected: str) -> None:
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    query = kernel.GetModuleFileNameW
    query.argtypes = [wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD]
    query.restype = wintypes.DWORD
    buffer = ctypes.create_unicode_buffer(32768)
    length = query(handle, buffer, len(buffer))
    if not 0 < length < len(buffer):
        raise OSError(ctypes.get_last_error(), "loaded_native_path_unavailable")
    loaded = Path(buffer.value)
    if loaded.resolve(strict=True) != path.resolve(strict=True):
        raise RuntimeError("loaded_native_path_mismatch")
    check_native_identity(loaded, expected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--profile-sid", required=True, help="Verified, capability-free AppContainer"
    )
    parser.add_argument("--expected-version", default="0.10.35")
    parser.add_argument("--expected-native-sha256", help="Verify the copied DLL before loading it")
    parser.add_argument(
        "--isolation-device", choices=[item.value for item in DeviceAccess], default="none"
    )
    parser.add_argument(
        "--loopback-ports", type=int, nargs=4, help="Owned IPv4/IPv6 TCP/UDP listeners"
    )
    parser.add_argument(
        "--camera-check", type=int, choices=range(11), help="Explicit, bounded camera diagnostic"
    )
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    if args.loopback_ports is not None and (
        args.isolation_device != "webcam"
        or args.expected_native_sha256 is None
        or any(not 0 < port < 65536 for port in args.loopback_ports)
    ):
        parser.error("Loopback diagnostics require webcam-only isolation and a pinned native DLL")
    if args.isolation_device != "none" and args.loopback_ports is None:
        parser.error("Webcam-only diagnostics require the explicit loopback check")
    if args.camera_check is not None and args.loopback_ports is None:
        parser.error("Camera diagnostics require the explicit loopback check")
    if args.expected_native_sha256 is not None and not re.fullmatch(
        r"[0-9a-f]{64}", args.expected_native_sha256
    ):
        parser.error("Use a lowercase SHA-256 for the native candidate")
    try:
        policy = AppContainerPolicy(args.profile_sid, DeviceAccess(args.isolation_device))
    except ValueError:
        parser.error("Invalid AppContainer identity")
    report_path = args.report.absolute()
    if report_path.exists() or any(
        path.is_symlink() or path.is_junction() for path in (report_path, *report_path.parents)
    ):
        parser.error("Use a new, unlinked report path; existing evidence is preserved")
    # The launcher also checks its child, but the standalone EXE must fail closed on its own.
    policy.verify_current_process()
    installed = version("mediapipe")
    if installed != args.expected_version:
        parser.error(f"Expected MediaPipe {args.expected_version}; found {installed}.")
    native = None
    if args.expected_native_sha256 is not None:
        native = native_library_path().absolute()
        check_native_identity(native, args.expected_native_sha256)

    loopback_checks = {}

    def check_loopback(stage):
        if args.loopback_ports is not None:
            from loopback_probe import denied, probe

            loopback_checks[stage] = probe(args.loopback_ports)
            if not denied(loopback_checks[stage]):
                print(
                    json.dumps({"loopback_phase": stage, "results": loopback_checks[stage]}),
                    flush=True,
                )
                raise RuntimeError("loopback_access_denial_not_verified")

    check_loopback("before_native")

    import mediapipe as mp
    import numpy as np

    from gaze_mouse.tracking import _usable_frame, extract_observation

    if native is not None:
        from mediapipe.tasks.python.core import mediapipe_c_bindings

        # Reuse MediaPipe's loader; never replace its global library or register a new FFI.
        library = mediapipe_c_bindings.load_raw_library()
        check_loaded_native(library._handle, native, args.expected_native_sha256)

    received = []
    arrived = threading.Event()
    camera_metrics = None
    callback_times, callback_latencies = [], []

    def callback(result, output, timestamp_ms):
        observation = extract_observation(result, output.width, output.height, timestamp_ms / 1000)
        if camera_metrics is None:
            received.append(observation)
        else:
            now = time.monotonic()
            callback_times.append(now)
            callback_latencies.append(max(0, (now - observation.timestamp) * 1000))
            camera_metrics["callbacks"] += 1
            camera_metrics["tracked_callbacks"] += int(observation.confidence >= 0.6)
        arrived.set()

    options = mp.tasks.vision.FaceLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_path=str(model_path())),
        running_mode=mp.tasks.vision.RunningMode.LIVE_STREAM,
        num_faces=1,
        min_face_detection_confidence=0.6,
        min_face_presence_confidence=0.6,
        min_tracking_confidence=0.6,
        output_facial_transformation_matrixes=True,
        result_callback=callback,
    )
    blank = mp.Image(
        image_format=mp.ImageFormat.SRGB, data=np.zeros((720, 1280, 3), dtype=np.uint8)
    )
    first_ms = int(time.monotonic() * 1000)
    with mp.tasks.vision.FaceLandmarker.create_from_options(options) as detector:
        for index in range(30):
            arrived.clear()
            detector.detect_async(blank, first_ms + index * 34)
            if not arrived.wait(2):
                raise RuntimeError("LIVE_STREAM callback timed out")
        check_loopback("native_active")
        if args.camera_check is not None:
            import cv2

            # Blank timestamps are synthetic; do not feed a future stamp into live metrics.
            time.sleep(max(0, (first_ms + 29 * 34 + 1) / 1000 - time.monotonic()))
            camera_metrics = {
                "frames_read": 0,
                "frames_submitted": 0,
                "callbacks": 0,
                "tracked_callbacks": 0,
                "resolution": None,
            }
            capture = cv2.VideoCapture(args.camera_check, cv2.CAP_MSMF)
            try:
                if not capture.isOpened():
                    raise RuntimeError("isolated_camera_open_failed")
                capture.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
                capture.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
                capture.set(cv2.CAP_PROP_FPS, 30)
                capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                deadline = time.monotonic() + 7
                last_ms = first_ms + 29 * 34
                failures = 0
                while time.monotonic() < deadline and camera_metrics["frames_read"] < 300:
                    ok, frame = capture.read()
                    if not ok or not _usable_frame(frame):
                        failures += 1
                        if failures >= 10:
                            raise RuntimeError("isolated_camera_read_failed")
                        time.sleep(0.03)
                        continue
                    failures = 0
                    camera_metrics["frames_read"] += 1
                    camera_metrics["resolution"] = [int(frame.shape[1]), int(frame.shape[0])]
                    image = mp.Image(
                        image_format=mp.ImageFormat.SRGB,
                        data=cv2.cvtColor(frame, cv2.COLOR_BGR2RGB),
                    )
                    stamp = max(last_ms + 1, int(time.monotonic() * 1000))
                    last_ms = stamp
                    detector.detect_async(image, stamp)
                    camera_metrics["frames_submitted"] += 1
            finally:
                capture.release()
    check_loopback("after_native")
    expected = [(first_ms + i * 34) / 1000 for i in range(30)]
    report = {
        "mediapipe_version": installed,
        "frames_submitted": 30,
        "frames_received": len(received),
        "timestamps_match": [item.timestamp for item in received] == expected,
        "all_blank_frames_rejected": len(received) == 30
        and all(item.confidence == 0 and not item.features for item in received),
        "camera_opened": camera_metrics is not None,
        "real_input_sent": False,
        "appcontainer_token_verified": True,
        "network_privacy_verified": False,
    }
    if native is not None:
        report.update(
            native_library_sha256=args.expected_native_sha256,
            loaded_native_verified=True,
        )
    if args.loopback_ports is not None:
        report.update(loopback_checks=loopback_checks, loopback_access_denial_verified=True)
    if camera_metrics is not None:
        duration = callback_times[-1] - callback_times[0] if len(callback_times) > 1 else 0
        camera_metrics.update(
            callback_fps=(len(callback_times) - 1) / duration if duration else 0.0,
            callback_latency_median_ms=statistics.median(callback_latencies)
            if callback_latencies
            else None,
        )
        report["camera_metrics"] = camera_metrics
        report["real_face_tracking_observed"] = camera_metrics["tracked_callbacks"] > 0
    report_path.parent.mkdir(parents=True, exist_ok=True)
    with report_path.open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2)
    if not report["timestamps_match"] or not report["all_blank_frames_rejected"]:
        raise RuntimeError("Synthetic tracking compatibility failed")
    if camera_metrics is not None and not camera_metrics["callbacks"]:
        raise RuntimeError("isolated_camera_callbacks_missing")
    print("30 blank callbacks verified; optional diagnostics recorded; privacy approval unchanged.")


if __name__ == "__main__":
    main()
