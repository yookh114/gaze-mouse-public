"""Synthetic images only; local preview never enters the gaze/numeric wire schema."""

import json
from dataclasses import replace
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from gaze_mouse.camera_preview import (
    MAX_JPEG_BYTES,
    MAX_PREVIEW_MESSAGE_BYTES,
    decode_camera_message,
    decode_preview,
    encode_preview,
    jpeg_size,
    make_preview,
)
from gaze_mouse.camera_protocol import MAX_MESSAGE_BYTES, decode_message, encode_message
from gaze_mouse.core import FrameObservation


def test_local_preview_round_trip_is_distinct_from_numeric_observations(preview_frame):
    wire = encode_preview(preview_frame)
    assert decode_preview(wire) == preview_frame
    assert decode_camera_message(wire, allow_preview=True) == ("preview", preview_frame)
    with pytest.raises(ValueError):
        decode_message(wire)
    with pytest.raises(ValueError):
        decode_camera_message(wire)
    assert "jpeg=" not in repr(preview_frame)
    assert len(wire) < MAX_PREVIEW_MESSAGE_BYTES


def test_numeric_limits_and_schema_remain_unchanged_when_preview_enabled():
    observation = FrameObservation(10, 1, (0.1,) * 8)
    wire = encode_message("observation", observation)
    assert decode_camera_message(wire, allow_preview=True) == ("observation", observation)
    padded = wire[:-1] + b" " * MAX_MESSAGE_BYTES + b"\n"
    with pytest.raises(ValueError, match="message_size"):
        decode_camera_message(padded, allow_preview=True)


@pytest.mark.parametrize(
    "field,value",
    [
        ("width", 319),
        ("height", True),
        ("timestamp", float("nan")),
        ("confidence", 2),
        ("left_eye_open", float("inf")),
        ("right_eye_open", "0.1"),
    ],
)
def test_invalid_metadata_cannot_reach_gui_image_decoder(preview_frame, field, value):
    with pytest.raises(ValueError):
        replace(preview_frame, **{field: value})


@pytest.mark.parametrize(
    "damage", ["duplicate", "encoding", "oversize", "extra", "version", "dimensions"]
)
def test_malformed_preview_is_rejected(preview_frame, damage):
    wire = encode_preview(preview_frame)
    value = json.loads(wire)
    if damage == "duplicate":
        wire = wire.replace(b'"v":1', b'"v":1,"v":1')
    elif damage == "oversize":
        wire = b" " * (MAX_PREVIEW_MESSAGE_BYTES + 1) + b"\n"
    else:
        if damage == "encoding":
            value["value"]["jpeg"] = "not JPEG!!!"
        elif damage == "extra":
            value["value"]["screen"] = "forbidden"
        elif damage == "version":
            value["v"] = True
        else:
            value["value"]["width"] = 99999
        wire = json.dumps(value).encode() + b"\n"
    with pytest.raises(ValueError):
        decode_preview(wire)


def test_actual_jpeg_dimensions_are_checked_independently_of_declared_metadata(preview_frame):
    image = bytearray(preview_frame.jpeg)
    start = image.index(b"\xff\xc0")
    image[start + 5 : start + 9] = b"\xff\xff\xff\xff"
    with pytest.raises(ValueError, match="dimensions_exceeded"):
        jpeg_size(bytes(image))
    with pytest.raises(ValueError, match="jpeg_size"):
        jpeg_size(b"\xff\xd8" + b"x" * MAX_JPEG_BYTES + b"\xff\xd9")


def test_preview_uses_same_inference_frame_and_retains_anatomical_eye_values():
    rgb = np.zeros((720, 1280, 3), np.uint8)
    points = [SimpleNamespace(x=0.5, y=0.5) for _ in range(478)]
    points[468] = SimpleNamespace(x=0.3, y=0.4)
    points[473] = SimpleNamespace(x=0.7, y=0.4)
    observation = FrameObservation(12, 1, (0.1,) * 8, 0.3, 0, 0.3, 0.1)
    frame = make_preview(rgb, SimpleNamespace(face_landmarks=[points]), observation)
    assert (
        frame.timestamp,
        frame.width,
        frame.height,
        frame.left_eye_open,
        frame.right_eye_open,
    ) == (12, 320, 180, 0.3, 0.1)
    rendered = cv2.imdecode(np.frombuffer(frame.jpeg, np.uint8), cv2.IMREAD_COLOR)
    assert rendered.shape == (180, 320, 3) and rendered.max() > 100
    assert not rgb.any()  # Never paint onto the inference input or retain a full-resolution copy.


def test_face_loss_still_shows_video_without_claiming_eye_recognition():
    frame = make_preview(
        np.zeros((480, 640, 3), np.uint8),
        SimpleNamespace(face_landmarks=[]),
        FrameObservation(5, 0),
    )
    assert (
        frame.width,
        frame.height,
        frame.confidence,
        frame.left_eye_open,
        frame.right_eye_open,
    ) == (240, 180, 0, None, None)
