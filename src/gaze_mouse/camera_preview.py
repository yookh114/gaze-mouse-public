"""Bounded, memory-only local camera preview; never a Jev or diagnostic payload."""

import base64
import binascii
import json
import math
from dataclasses import dataclass, field

from .camera_protocol import decode_message
from .core import FrameObservation

MAX_JPEG_BYTES = 32768
MAX_PREVIEW_MESSAGE_BYTES = 49152
PREVIEW_WIDTH, PREVIEW_HEIGHT = 320, 180


def jpeg_size(data: bytes) -> tuple[int, int]:
    """Check the JPEG's own dimensions before any GUI/native image decoder runs."""
    if type(data) is not bytes or not 4 <= len(data) <= MAX_JPEG_BYTES:
        raise ValueError("invalid_preview_jpeg_size")
    if not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9"):
        raise ValueError("invalid_preview_jpeg")
    offset = 2
    dimensions = None
    while offset + 4 < len(data):
        if data[offset] != 255:
            raise ValueError("invalid_preview_jpeg_marker")
        while offset < len(data) and data[offset] == 255:
            offset += 1
        if offset + 3 >= len(data):
            break
        marker = data[offset]
        size = int.from_bytes(data[offset + 1 : offset + 3], "big")
        if size < 2 or offset + size + 1 > len(data):
            raise ValueError("invalid_preview_jpeg_segment")
        if marker == 0xDA:
            if dimensions is not None:
                return dimensions
            break
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            if marker not in (0xC0, 0xC2) or dimensions is not None:
                raise ValueError("unsupported_preview_jpeg")
            if size != 17 or data[offset + 3] != 8 or data[offset + 8] != 3:
                raise ValueError("unsupported_preview_jpeg")
            height = int.from_bytes(data[offset + 4 : offset + 6], "big")
            width = int.from_bytes(data[offset + 6 : offset + 8], "big")
            if not 1 <= width <= PREVIEW_WIDTH or not 1 <= height <= PREVIEW_HEIGHT:
                raise ValueError("preview_jpeg_dimensions_exceeded")
            dimensions = width, height
        if marker == 0xD9:
            break
        offset += size + 1
    raise ValueError("missing_preview_jpeg_dimensions")


@dataclass(frozen=True)
class CameraPreviewFrame:
    timestamp: float
    width: int
    height: int
    jpeg: bytes = field(repr=False)
    confidence: float = 0.0
    left_eye_open: float | None = None
    right_eye_open: float | None = None

    def __post_init__(self):
        if (
            type(self.timestamp) not in (int, float)
            or not math.isfinite(self.timestamp)
            or not 0 <= self.timestamp <= 1e12
            or type(self.width) is not int
            or type(self.height) is not int
            or jpeg_size(self.jpeg) != (self.width, self.height)
            or type(self.confidence) not in (int, float)
            or not 0 <= self.confidence <= 1
        ):
            raise ValueError("invalid_camera_preview")
        for value in (self.left_eye_open, self.right_eye_open):
            if value is not None and (type(value) not in (int, float) or not 0 <= value <= 4):
                raise ValueError("invalid_preview_eye_state")


def encode_preview(frame: CameraPreviewFrame) -> bytes:
    if not isinstance(frame, CameraPreviewFrame):
        raise ValueError("invalid_camera_preview")
    value = {
        "timestamp": frame.timestamp,
        "width": frame.width,
        "height": frame.height,
        "jpeg": base64.b64encode(frame.jpeg).decode("ascii"),
        "confidence": frame.confidence,
        "left_eye_open": frame.left_eye_open,
        "right_eye_open": frame.right_eye_open,
    }
    return (
        json.dumps({"v": 1, "kind": "preview", "value": value}, separators=(",", ":")) + "\n"
    ).encode("ascii")


def _envelope(encoded):
    if (
        type(encoded) is not bytes
        or not 0 < len(encoded) <= MAX_PREVIEW_MESSAGE_BYTES
        or not encoded.endswith(b"\n")
    ):
        raise ValueError("invalid_preview_message_size")

    def unique(pairs):
        value = dict(pairs)
        if len(value) != len(pairs):
            raise ValueError("duplicate_preview_field")
        return value

    try:
        return json.loads(encoded.decode("ascii"), object_pairs_hook=unique)
    except (UnicodeError, RecursionError) as error:
        raise ValueError("invalid_preview_message") from error


def decode_preview(encoded) -> CameraPreviewFrame:
    value = _envelope(encoded)
    if (
        type(value) is not dict
        or set(value) != {"v", "kind", "value"}
        or type(value["v"]) is not int
        or value["v"] != 1
        or value["kind"] != "preview"
        or type(value["value"]) is not dict
        or set(value["value"]) != set(CameraPreviewFrame.__dataclass_fields__)
    ):
        raise ValueError("invalid_preview_envelope")
    payload = value["value"].copy()
    if type(payload["jpeg"]) is not str or len(payload["jpeg"]) > (MAX_JPEG_BYTES + 2) // 3 * 4:
        raise ValueError("invalid_preview_jpeg_encoding")
    try:
        payload["jpeg"] = base64.b64decode(payload["jpeg"], validate=True)
    except (ValueError, binascii.Error) as error:
        raise ValueError("invalid_preview_jpeg_encoding") from error
    return CameraPreviewFrame(**payload)


def decode_camera_message(encoded, *, allow_preview=False):
    if allow_preview:
        value = _envelope(encoded)
        if type(value) is dict and value.get("kind") == "preview":
            return "preview", decode_preview(encoded)
    # Numeric observations retain their original 4096-byte schema and freshness rules.
    return decode_message(encoded)


def make_preview(rgb, result, observation: FrameObservation) -> CameraPreviewFrame | None:
    """Downsample the same inference output, mark eyes/irises, never reopen a camera."""
    import cv2
    import numpy as np

    height, width = rgb.shape[:2]
    ratio = min(PREVIEW_WIDTH / width, PREVIEW_HEIGHT / height)
    size = max(1, round(width * ratio)), max(1, round(height * ratio))
    image = cv2.cvtColor(cv2.resize(rgb, size, interpolation=cv2.INTER_AREA), cv2.COLOR_RGB2BGR)
    if len(result.face_landmarks) == 1 and len(result.face_landmarks[0]) >= 478:
        points = result.face_landmarks[0]
        color = (80, 190, 40) if observation.confidence >= 0.6 else (20, 150, 230)
        for indices, iris in (
            ((33, 160, 158, 133, 153, 144), 468),
            ((362, 385, 387, 263, 373, 380), 473),
        ):
            if any(
                not math.isfinite(v) or not -1 <= v <= 2
                for i in (*indices, iris)
                for v in (points[i].x, points[i].y)
            ):
                continue
            polygon = np.array(
                [(round(points[i].x * size[0]), round(points[i].y * size[1])) for i in indices],
                np.int32,
            )
            cv2.polylines(image, [polygon], True, (0, 0, 0), 3, cv2.LINE_AA)
            cv2.polylines(image, [polygon], True, color, 1, cv2.LINE_AA)
            center = (round(points[iris].x * size[0]), round(points[iris].y * size[1]))
            cv2.circle(image, center, 2, (0, 0, 0), 3, cv2.LINE_AA)
            cv2.circle(image, center, 2, color, 1, cv2.LINE_AA)
    for quality in (55, 30):
        try:
            ok, encoded = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])
        except cv2.error:
            return None  # Keep numeric tracking independent; the viewer clears missing video.
        if ok and encoded.nbytes <= MAX_JPEG_BYTES:
            return CameraPreviewFrame(
                observation.timestamp,
                *size,
                encoded.tobytes(),
                observation.confidence,
                observation.left_eye_open,
                observation.right_eye_open,
            )
    # The viewer reports a missing/stale preview; gaze observations still take priority.
    return None
