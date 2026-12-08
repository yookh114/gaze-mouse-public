"""Capture/inference runs in a disposable child process, with a latest-only mailbox."""

from __future__ import annotations

import math
import queue
import threading
import time
from dataclasses import replace

import numpy as np

from .camera_preview import make_preview
from .camera_worker import CameraWorker as CameraWorker
from .core import CameraPipelineSample, FrameObservation
from .windows_isolation import AppContainerPolicy, DeviceAccess, IsolationError

# Explicitly enabled for the user's experimental camera/input work (2026-10-23).
# This is not privacy approval; webcam-only isolation and live policy checks remain required.
CAMERA_PRIVACY_BLOCK = ""


def extract_observation(result, width: int, height: int, timestamp: float) -> FrameObservation:
    if len(result.face_landmarks) != 1 or len(result.face_landmarks[0]) < 478:
        return FrameObservation(timestamp, 0)
    points = np.array([(p.x * width, p.y * height) for p in result.face_landmarks[0]])
    if not np.isfinite(points).all():
        return FrameObservation(timestamp, 0)

    def eye(c1, c2, up1, down1, up2, down2, iris):
        axis = points[c2] - points[c1]
        length = np.linalg.norm(axis)
        if length < 8:
            raise ValueError("eye_too_small")
        horizontal = axis / length
        vertical = np.array([-horizontal[1], horizontal[0]])
        relative = points[iris] - (points[c1] + points[c2]) / 2
        ear = (
            np.linalg.norm(points[up1] - points[down1])
            + np.linalg.norm(points[up2] - points[down2])
        ) / (2 * length)
        return (
            float(relative @ horizontal / length),
            float(relative @ vertical / length),
            float(ear),
        )

    try:
        lx, ly, le = eye(33, 133, 160, 144, 158, 153, 468)
        rx, ry, re = eye(362, 263, 385, 380, 387, 373, 473)
    except ValueError:
        return FrameObservation(timestamp, 0)
    if not result.facial_transformation_matrixes:
        return FrameObservation(timestamp, 0)
    pose = np.asarray(result.facial_transformation_matrixes[0])
    if pose.shape != (4, 4) or not np.isfinite(pose).all():
        return FrameObservation(timestamp, 0)
    rotation = pose[:3, :3]
    yaw = math.atan2(-rotation[2, 0], math.hypot(rotation[0, 0], rotation[1, 0]))
    pitch, roll = (
        math.atan2(rotation[2, 1], rotation[2, 2]),
        math.atan2(rotation[1, 0], rotation[0, 0]),
    )
    scale = float(np.linalg.norm(points[33] - points[263]) / width)
    center = (points[33] + points[263]) / (2 * np.array([width, height]))
    if not ((center >= 0) & (center <= 1)).all():
        return FrameObservation(timestamp, 0)
    mouth = float(
        np.linalg.norm(points[13] - points[14]) / max(1, np.linalg.norm(points[61] - points[291]))
    )
    # Aggregate openness is reserved for bilateral blink gestures.
    # FaceLandmarker does not expose a calibrated confidence per result: 1 is a quality gate.
    valid = scale > 0.07 and abs(yaw) < 0.65 and abs(pitch) < 0.65
    return FrameObservation(
        timestamp,
        float(valid),
        (lx, ly, rx, ry, yaw, pitch, roll, scale),
        max(le, re),
        mouth,
        left_eye_open=re,
        right_eye_open=le,
        face_center=(float(center[0]), float(center[1])),
    )


def _replace(mailbox, value):
    try:
        mailbox.put_nowait(value)
    except queue.Full:
        try:
            mailbox.get_nowait()
        except queue.Empty:
            pass
        try:
            mailbox.put_nowait(value)
        except queue.Full:
            pass


def _usable_frame(frame) -> bool:
    return (
        isinstance(frame, np.ndarray)
        and frame.dtype == np.uint8
        and frame.ndim == 3
        and frame.shape[2] == 3
        and frame.shape[0] > 0
        and frame.shape[1] > 0
    )


def camera_process(
    camera: int,
    model: str,
    mailbox,
    stop,
    *,
    isolation=None,
    preview=False,
    preview_request: threading.Event | None = None,
):
    capture = None
    try:
        if CAMERA_PRIVACY_BLOCK:
            raise RuntimeError(CAMERA_PRIVACY_BLOCK)
        if (
            not isinstance(isolation, AppContainerPolicy)
            or isolation.device is not DeviceAccess.WEBCAM
        ):
            raise IsolationError("capture_requires_webcam_only_appcontainer")
        isolation.verify_current_process()
        if stop.is_set():
            return
        import cv2
        import mediapipe

        # MSMF received real frames in the approved isolated device check. Opening
        # alone is not enough: release a non-producing backend before trying another.
        deadline = time.monotonic() + 3
        for backend in (cv2.CAP_MSMF, cv2.CAP_DSHOW):
            if stop.is_set():
                return
            if time.monotonic() >= deadline:
                break
            ready = False
            try:
                capture = cv2.VideoCapture(camera, backend)
                if not capture.isOpened():
                    continue
                capture.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
                capture.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
                capture.set(cv2.CAP_PROP_FPS, 30)
                capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                for _ in range(10):
                    if stop.is_set() or time.monotonic() >= deadline:
                        break
                    ok, warmup = capture.read()
                    ready = bool(ok and _usable_frame(warmup))
                    del warmup
                    if ready or stop.wait(0.03):
                        break
            except cv2.error:
                ready = False
            finally:
                if not ready and capture is not None:
                    capture.release()
                    capture = None
            if ready:
                break
        if stop.is_set():
            return
        if capture is None:
            raise RuntimeError("카메라를 열지 못했습니다. 권한 또는 사용 중인 앱을 확인하세요.")

        last_preview_ms = -1000
        offered = completed = 0
        pipeline_lock = threading.Lock()

        def callback(result, output, timestamp_ms):
            nonlocal last_preview_ms, completed
            if stop.is_set():
                return
            with pipeline_lock:
                completed += 1
                timing = CameraPipelineSample(offered, completed, time.monotonic())
            obs = extract_observation(result, output.width, output.height, timestamp_ms / 1000)
            if not stop.is_set():
                _replace(mailbox, ("observation", replace(obs, pipeline=timing)))
            if (
                preview
                and not stop.is_set()
                and timestamp_ms - last_preview_ms >= 125
                and (preview_request is None or preview_request.is_set())
            ):
                last_preview_ms = timestamp_ms
                if preview_request is not None:
                    preview_request.clear()
                try:
                    frame = make_preview(output.numpy_view(), result, obs)
                    if frame is not None and not stop.is_set():
                        _replace(mailbox, ("preview", frame))
                finally:
                    if preview_request is not None and not stop.is_set():
                        _replace(mailbox, ("preview_ack", None))

        options = mediapipe.tasks.vision.FaceLandmarkerOptions(
            base_options=mediapipe.tasks.BaseOptions(model_asset_path=model),
            running_mode=mediapipe.tasks.vision.RunningMode.LIVE_STREAM,
            num_faces=1,
            min_face_detection_confidence=0.6,
            min_face_presence_confidence=0.6,
            min_tracking_confidence=0.6,
            output_facial_transformation_matrixes=True,
            result_callback=callback,
        )
        last_ms, failures = 0, 0
        with mediapipe.tasks.vision.FaceLandmarker.create_from_options(options) as landmarker:
            while not stop.is_set():
                ok, frame = capture.read()
                if stop.is_set():
                    break
                if not ok or not _usable_frame(frame):
                    failures += 1
                    if failures >= 10:
                        raise RuntimeError("카메라 프레임을 읽지 못했습니다.")
                    stop.wait(0.03)
                    continue
                failures = 0
                timestamp_ms = int(time.monotonic() * 1000)
                if timestamp_ms <= last_ms:
                    continue  # Live-stream frames need distinct source timestamps, never future ones.
                last_ms = timestamp_ms
                image = mediapipe.Image(
                    image_format=mediapipe.ImageFormat.SRGB,
                    data=cv2.cvtColor(frame, cv2.COLOR_BGR2RGB),
                )
                with pipeline_lock:
                    offered += 1
                landmarker.detect_async(image, timestamp_ms)
    except (RuntimeError, ValueError, OSError) as exc:
        if CAMERA_PRIVACY_BLOCK or stop is None or not stop.is_set():
            _replace(mailbox, ("error", str(exc)))
    finally:
        if capture is not None:
            capture.release()
