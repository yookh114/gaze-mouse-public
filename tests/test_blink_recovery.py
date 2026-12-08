"""Synthetic eye reopening must not change a calibrated pointer or its filter history."""

from dataclasses import asdict
from types import SimpleNamespace

import pytest

from gaze_mouse import app
from gaze_mouse.benchmark import TargetingMethod
from gaze_mouse.calibration import CalibrationProfile
from gaze_mouse.core import BlinkRecovery, ControlMode, FrameObservation


@pytest.mark.parametrize("degree", [2, 3])
def test_reopening_landmarks_do_not_pollute_calibrated_gaze(window, monkeypatch, degree):
    window.timer.stop()
    window.hide()
    window.targeting = TargetingMethod.SEMANTIC
    clock = [10.0]
    window.input.clock = lambda: clock[0]
    monkeypatch.setattr(app, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    profile = CalibrationProfile(
        camera=0,
        width=1920,
        height=1080,
        mean=[0, 0],
        scale=[1, 1],
        coefficients=[[960, 540], [400, 0], [0, 300], [0, 0], [0, 0], [0, 0]]
        + ([[60, 0], [10, 15], [15, 10], [0, 60]] if degree == 3 else []),
        correction=[[0, 0], [0, 0], [0, 0]],
        degree=degree,
    )
    window.profile = profile
    window.width_px, window.height_px = profile.width, profile.height
    profile.save(window.profile_path)
    saved = window.profile_path.read_bytes()
    original = asdict(profile)
    window.session_calibrated = True
    semantic_calls = []
    monkeypatch.setattr(window, "semantic_tick", semantic_calls.append)
    window.input.arm(True)

    def observe(timestamp, openness, offset):
        clock[0] = timestamp
        features = (offset, offset, offset, offset, 0, 0, 0, 0.2)
        window.on_observation(FrameObservation(timestamp, 1, features, openness))

    observe(10.0, 0.3, 0)
    filtered = [vars(value).copy() for value in window.filters]
    semantic_calls.clear()
    # The first open frame exceeds the blink threshold but its iris is still misplaced.
    for timestamp, openness in ((10.05, 0.05), (10.16, 0.05), (10.20, 0.20), (10.22, 0.3)):
        observe(timestamp, openness, 0.8)
        assert window.gaze == (960, 540)
        assert [vars(value) for value in window.filters] == filtered
        assert not semantic_calls
    for timestamp in (10.25, 10.28):
        observe(timestamp, 0.3, 0.8)
        assert window.gaze == (960, 540)
    observe(10.32, 0.3, 0)
    assert [vars(value) for value in window.filters] == filtered
    observe(10.35, 0.3, 0)
    assert [vars(value) for value in window.filters] == filtered
    observe(10.38, 0.3, 0)
    assert window.gaze == (960, 540)
    assert window.gaze_timestamp == 10.38
    assert semantic_calls == [10.38]
    assert asdict(profile) == original
    assert window.profile_path.read_bytes() == saved
    assert not any(event[0] in ("left", "right") for event in window.input.backend.events)
    # Recovery must also release the pointer to follow a deliberate new fixation.
    observe(10.45, 0.3, 0.3)
    assert window.gaze[0] > 960 and window.gaze[1] > 540


def test_edge_clipping_cannot_fake_stability_after_a_blink(window, monkeypatch):
    window.timer.stop()
    window.hide()
    window.targeting = TargetingMethod.DIRECT
    now = [10.0]
    monkeypatch.setattr(app, "time", SimpleNamespace(monotonic=lambda: now[0]))
    window.input.clock = lambda: now[0]
    window.profile = SimpleNamespace(predict_unclipped=lambda f, **kw: f[:2])
    window.input.arm(True)

    def observe(t, x, eye=0.3):
        now[0] = t
        window.on_observation(FrameObservation(t, 1, (x, x) + (0.0,) * 6, eye))

    observe(10.0, 100)
    observe(10.04, -10, eye=0.04)
    for t, x in [(10.08, -100), (10.12, -250), (10.16, -130), (10.20, -300)]:
        observe(t, x)
        assert window.gaze_timestamp == 10 and window.gaze == (100, 100)
    assert window.blink_recovery.recovering
    assert all(e == ("move", 100, 100) for e in window.input.backend.events)
    observe(10.24, -303)
    observe(10.28, -305)
    assert window.gaze_timestamp == 10.28 and not window.blink_recovery.recovering
    assert [axis.raw for axis in window.filters] == [0, 0]


@pytest.mark.parametrize("side", ["left", "right", "both"])
def test_recovery_requires_both_eyes_fully_open_for_a_continuous_interval(side):
    recovery = BlinkRecovery()
    assert recovery.update(FrameObservation(10, 1, eye_open=0.3), 0.19)
    closed = FrameObservation(
        10.04,
        1,
        eye_open=0.05 if side == "both" else 0.3,
        left_eye_open=0.3 if side == "right" else 0.05,
        right_eye_open=0.3 if side == "left" else 0.05,
    )
    assert not recovery.update(closed, 0.19)
    for timestamp, openness in ((10.08, 0.20), (10.16, 0.3), (10.20, 0.3), (10.24, 0.3)):
        assert not recovery.update(FrameObservation(timestamp, 1, eye_open=openness), 0.19)
    assert recovery.update(FrameObservation(10.29, 1, eye_open=0.3), 0.19)


@pytest.mark.parametrize("interruption", ["loss", "gap", "duplicate", "closed", "partial"])
def test_recovery_cannot_be_shortened_by_interrupted_or_sparse_samples(interruption):
    recovery = BlinkRecovery()
    assert not recovery.update(FrameObservation(10, 1, eye_open=0.05), 0.19)
    assert not recovery.update(FrameObservation(10.05, 1, eye_open=0.3), 0.19)
    timestamp = 10.4 if interruption == "gap" else 10.05 if interruption == "duplicate" else 10.1
    confidence = 0 if interruption == "loss" else 1
    openness = 0.05 if interruption == "closed" else 0.20 if interruption == "partial" else 0.3
    assert not recovery.update(FrameObservation(timestamp, confidence, eye_open=openness), 0.19)
    assert not recovery.update(FrameObservation(timestamp + 0.04, 1, eye_open=0.3), 0.19)
    # Two widely spaced frames are still insufficient to establish recovery.
    if interruption not in ("gap", "duplicate"):
        assert not recovery.update(FrameObservation(timestamp + 0.20, 1, eye_open=0.3), 0.19)
    assert recovery.update(FrameObservation(timestamp + 0.24, 1, eye_open=0.3), 0.19)


def test_continuous_open_eye_tracking_does_not_add_a_recovery_delay():
    recovery = BlinkRecovery()
    assert all(
        recovery.update(FrameObservation(10 + index / 30, 1, eye_open=0.3), 0.19)
        for index in range(30)
    )


def test_sparse_normal_tracking_does_not_invent_an_unobserved_blink():
    recovery = BlinkRecovery()
    assert all(
        recovery.update(FrameObservation(timestamp, 1, eye_open=0.3), 0.19)
        for timestamp in (10, 10.1, 10.249, 10.701, 11.5)
    )


def test_recovery_waits_for_stable_predictions_without_pulling_to_preblink_fixation():
    recovery = BlinkRecovery(stability_radius_px=25)
    assert recovery.update(FrameObservation(10, 1, eye_open=0.3), 0.19, point=(100, 200))
    assert not recovery.update(FrameObservation(10.04, 1, eye_open=0.05), 0.19)
    for timestamp, point in (
        (10.08, (500, 500)),
        (10.12, (900, 100)),
        (10.16, (700, 800)),
        (10.20, (200, 900)),
        (10.24, (790, 600)),
        (10.28, (800, 605)),
    ):
        assert not recovery.update(FrameObservation(timestamp, 1, eye_open=0.3), 0.19, point=point)
    assert recovery.unstable_frames > 0
    assert recovery.update(FrameObservation(10.32, 1, eye_open=0.3), 0.19, point=(795, 602))
    assert not recovery.recovering  # A new fixation can be far from (100, 200).


def test_stable_recovery_still_requires_the_full_ninety_millisecond_interval():
    recovery = BlinkRecovery(stability_radius_px=25)
    recovery.update(FrameObservation(10, 1, eye_open=0.05), 0.19)
    for timestamp in (10.04, 10.07, 10.10):
        assert not recovery.update(
            FrameObservation(timestamp, 1, eye_open=0.3), 0.19, point=(100, 200)
        )
    assert recovery.update(FrameObservation(10.14, 1, eye_open=0.3), 0.19, point=(100, 200))


def test_missing_prediction_cannot_bridge_two_stable_recovery_samples():
    recovery = BlinkRecovery(stability_radius_px=25)
    recovery.update(FrameObservation(10, 1, eye_open=0.05), 0.19)
    for timestamp, point in (
        (10.04, (100, 200)),
        (10.08, None),
        (10.12, (100, 200)),
        (10.16, (100, 200)),
    ):
        assert not recovery.update(FrameObservation(timestamp, 1, eye_open=0.3), 0.19, point=point)
    assert recovery.update(FrameObservation(10.20, 1, eye_open=0.3), 0.19, point=(100, 200))


@pytest.mark.parametrize("timestamp", [10.0, 9.95, float("nan"), 10.2, -1.0])
def test_replayed_or_invalid_observation_cannot_reset_pointer_filter_or_eye_state(
    window, monkeypatch, timestamp
):
    window.timer.stop()
    window.hide()
    window.targeting = TargetingMethod.DIRECT
    clock = [10.0]
    window.input.clock = lambda: clock[0]
    monkeypatch.setattr(app, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    prediction = [(100, 200)]
    window.profile = SimpleNamespace(
        predict_unclipped=lambda features, *, face_center=None: prediction[0]
    )
    window.session_calibrated = True
    window.input.arm(True)
    current = FrameObservation(10, 1, (0.1,) * 8, 0.3)
    window.on_observation(current)
    filters = [vars(value).copy() for value in window.filters]
    gestures = vars(window.gestures).copy()
    events = list(window.input.backend.events)
    prediction[0] = (900, 800)
    clock[0] = 10.1
    window.on_observation(FrameObservation(timestamp, 1, (0.1,) * 8, 0.05))
    assert window.latest is current
    assert window.gaze == (100, 200)
    assert [vars(value) for value in window.filters] == filters
    assert vars(window.gestures) == gestures
    assert window.input.backend.events == events


@pytest.mark.parametrize("gesture", ["double-blink", "left-wink", "right-wink", "long-closure"])
def test_click_gestures_keep_the_preblink_target_during_recovery(window, monkeypatch, gesture):
    window.timer.stop()
    window.hide()
    window.targeting = TargetingMethod.DIRECT
    clock = [10.0]
    window.input.clock = lambda: clock[0]
    monkeypatch.setattr(app, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    predicted = [(100, 200)]
    window.profile = SimpleNamespace(
        predict_unclipped=lambda features, *, face_center=None: predicted[0]
    )
    window.session_calibrated = True
    window.gestures.wink_enabled = True
    window.input.arm(True)

    def observe(timestamp, left=0.3, right=0.3):
        clock[0] = timestamp
        window.on_observation(
            FrameObservation(timestamp, 1, (0.1,) * 8, max(left, right), 0, left, right)
        )

    observe(10)
    predicted[0] = (900, 800)
    if gesture == "long-closure":
        for index in range(13):
            observe(10.04 + index * 0.1, 0.05, 0.05)
        observe(11.28)
    elif gesture == "double-blink":
        for timestamp in (10.04, 10.16):
            observe(timestamp, 0.05, 0.05)
        observe(10.20)
        for timestamp in (10.24, 10.36):
            observe(timestamp, 0.05, 0.05)
        observe(10.40)
    else:
        closed = (0.05, 0.3) if gesture == "left-wink" else (0.3, 0.05)
        for timestamp in (10.04, 10.16):
            observe(timestamp, *closed)
        observe(10.20)
    button = "right" if gesture in ("right-wink", "long-closure") else "left"
    clicks = [event for event in window.input.backend.events if event[0] != "move"]
    assert clicks == [(button, True), (button, False)]
    assert all(
        event == ("move", 100, 200) for event in window.input.backend.events if event[0] == "move"
    )
    assert window.gaze == (100, 200) and window.blink_recovery.recovering


def test_scroll_waits_for_recovered_eyes_instead_of_scrolling_through_a_blink(window, monkeypatch):
    window.timer.stop()
    window.hide()
    clock = [10.0]
    window.input.clock = lambda: clock[0]
    monkeypatch.setattr(app, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    window.profile = SimpleNamespace(
        predict_unclipped=lambda features, *, face_center=None: (100, window.height_px * 0.9)
    )
    window.input.arm(True)
    window.input.set_mode(ControlMode.SCROLL)
    for timestamp, openness in (
        (10, 0.3),
        (10.04, 0.05),
        (10.16, 0.05),
        (10.20, 0.3),
        (10.24, 0.3),
        (10.28, 0.3),
    ):
        clock[0] = timestamp
        window.on_observation(FrameObservation(timestamp, 1, (0.1,) * 8, openness))
        assert window.input.backend.events == [("wheel", -120)]
    clock[0] = 10.34
    window.on_observation(FrameObservation(clock[0], 1, (0.1,) * 8, 0.3))
    assert window.input.backend.events == [("wheel", -120)] * 2


@pytest.mark.parametrize("interruption", ["model_rejection", "watchdog_tick", "late_fresh_frame"])
def test_tracking_interruption_reacquires_without_the_previous_fixation(
    window, monkeypatch, interruption
):
    window.timer.stop()
    window.hide()
    window.targeting = TargetingMethod.DIRECT
    clock = [10.0]
    window.input.clock = lambda: clock[0]
    monkeypatch.setattr(app, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    prediction = [(100, 200)]

    def predict(features, *, face_center=None):
        if prediction[0] is None:
            raise ValueError("학습 자세 범위 초과")
        return prediction[0]

    window.profile = SimpleNamespace(predict_unclipped=predict)
    window.session_calibrated = True
    window.input.arm(True)

    def observe(timestamp):
        clock[0] = timestamp
        window.on_observation(FrameObservation(timestamp, 1, (0.1,) * 8, 0.3))

    observe(10.0)
    assert window.gaze == (100, 200)
    window.gestures.first_blink = 10.0
    window.zoom_pending = True
    prediction[0] = (500, 350)
    boundary = 10.27
    if interruption == "model_rejection":
        boundary = 10.04
        prediction[0] = None
        observe(boundary)
        prediction[0] = (500, 350)
    elif interruption == "watchdog_tick":
        clock[0] = boundary
        window.tick()
    else:
        observe(boundary)

    assert window.gaze is window.gaze_timestamp is window.overlay.point is window.anchor is None
    assert window.gestures.first_blink is None
    assert not window.zoom_pending and not window.input.active
    for elapsed in (0.04, 0.08, 0.12, 0.16):
        observe(boundary + elapsed)
    assert window.gaze == (500, 350)
    assert window.input.backend.events == [("move", 100, 200)]
