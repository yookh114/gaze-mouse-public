import queue
from types import SimpleNamespace

import numpy as np
import pytest

from gaze_mouse.core import FrameObservation
from gaze_mouse.tracking import camera_process, extract_observation
from gaze_mouse.windows_isolation import AppContainerPolicy


def test_direct_camera_worker_also_enforces_privacy_gate(monkeypatch):
    monkeypatch.setattr("gaze_mouse.tracking.CAMERA_PRIVACY_BLOCK", "explicit-test-block")
    mailbox = queue.Queue()
    camera_process(0, "unused-model", mailbox, None)
    assert mailbox.get_nowait() == ("error", "explicit-test-block")


def test_release_gate_removal_cannot_authorize_unisolated_capture(monkeypatch):
    monkeypatch.setattr("gaze_mouse.tracking.CAMERA_PRIVACY_BLOCK", "")
    for isolation in (None, AppContainerPolicy("S-1-15-2-123")):
        mailbox = queue.Queue()
        camera_process(0, "unused", mailbox, None, isolation=isolation)
        assert mailbox.get_nowait() == ("error", "capture_requires_webcam_only_appcontainer")


def face_result():
    points = [SimpleNamespace(x=0.5, y=0.5) for _ in range(478)]
    for index, x in [(33, 0.3), (133, 0.4), (362, 0.6), (263, 0.7), (468, 0.35), (473, 0.65)]:
        points[index].x = x
    for index in (160, 158, 385, 387):
        points[index].y = 0.47
    for index in (144, 153, 380, 373):
        points[index].y = 0.53
    return SimpleNamespace(face_landmarks=[points], facial_transformation_matrixes=[np.eye(4)])


@pytest.mark.parametrize("side", ["left", "right"])
def test_landmark_mapping_preserves_anatomical_wink_side(side):
    result = face_result()
    closed = (385, 380, 387, 373) if side == "left" else (160, 144, 158, 153)
    for index in closed:
        result.face_landmarks[0][index].y = 0.5
    observation = extract_observation(result, 1280, 720, 1)
    assert observation.confidence == 1
    assert getattr(observation, f"{side}_eye_open") == 0
    opposite = "right" if side == "left" else "left"
    assert getattr(observation, f"{opposite}_eye_open") > 0.3
    assert observation.eye_open > 0.3  # One-eye closure is not a bilateral blink.
    assert len(observation.features) == 8


@pytest.mark.parametrize("damage", ["no_face", "short_mesh", "nonfinite", "no_pose"])
def test_invalid_landmarks_are_not_used_for_pointer_motion(damage):
    result = face_result()
    if damage == "no_face":
        result.face_landmarks = []
    elif damage == "short_mesh":
        result.face_landmarks[0] = result.face_landmarks[0][:477]
    elif damage == "nonfinite":
        result.face_landmarks[0][33].x = float("nan")
    else:
        result.facial_transformation_matrixes = []
    assert extract_observation(result, 1280, 720, 1) == FrameObservation(1, 0)
