"""Actual dispatch timing must remain safe even when upstream UI validation is delayed."""

import ctypes
from types import SimpleNamespace
from uuid import uuid4

import pytest

from gaze_mouse.benchmark import ClickRunTags
from gaze_mouse.core import ClickPath, ControlMode, GestureEvent
from gaze_mouse.input import INPUT, InputController, RecordingBackend, WindowsInput


def test_delayed_validation_does_not_shorten_lock_after_actual_click():
    now = [10.25]
    backend = RecordingBackend()
    controller = InputController(backend, clock=lambda: now[0])
    controller.arm(True)
    controller.gesture(GestureEvent.LEFT)

    # The detector's lock may have expired relative to the earlier gesture,
    # but not relative to its delayed dispatch. Fresh tracking is still available.
    now[0] = 10.75
    controller.observe(now[0], True)
    controller.gesture(GestureEvent.RIGHT)
    assert backend.events == [("left", True), ("left", False)]

    now[0] = 10.25 + 0.6
    controller.observe(now[0], True)
    controller.gesture(GestureEvent.RIGHT)
    assert backend.events == [("left", True), ("left", False), ("right", True), ("right", False)]


def test_double_click_is_one_action_and_lock_starts_after_backend_finishes():
    now = [10.0]

    class Backend(RecordingBackend):
        def button(self, button, down):
            super().button(button, down)
            now[0] += 0.05

    backend = Backend()
    controller = InputController(backend, clock=lambda: now[0])
    controller.arm(True)
    controller.set_mode(ControlMode.DOUBLE)
    controller.gesture(GestureEvent.LEFT)
    finished = now[0]
    expected = [("left", True), ("left", False)] * 2
    assert backend.events == expected
    assert controller.mode is ControlMode.NORMAL

    now[0] = finished + 0.59
    controller.observe(now[0], True)
    controller.gesture(GestureEvent.LEFT)
    assert backend.events == expected
    now[0] = finished + 0.6
    controller.observe(now[0], True)
    controller.gesture(GestureEvent.LEFT)
    assert backend.events == expected + [("left", True), ("left", False)]


def test_lock_never_delays_emergency_drag_release_or_reset_on_resume():
    now = [10.0]
    backend = RecordingBackend()
    controller = InputController(backend, clock=lambda: now[0])
    controller.arm(True)
    controller.set_mode(ControlMode.DRAG)
    controller.gesture(GestureEvent.LEFT)
    now[0] += 0.1
    controller.observe(now[0], False)
    assert (controller.active, controller.held, backend.events) == (
        False,
        set(),
        [("left", True), ("left", False)],
    )
    controller.arm(True)
    controller.gesture(GestureEvent.RIGHT)
    assert backend.events == [("left", True), ("left", False)]


@pytest.mark.parametrize("event", [GestureEvent.TOGGLE_PAUSE, "left", None])
def test_non_click_events_cannot_default_to_left_click(event):
    backend = RecordingBackend()
    controller = InputController(backend, clock=lambda: 10)
    controller.arm(True)
    with pytest.raises(ValueError, match="invalid_input_gesture"):
        controller.gesture(event)
    assert (controller.active, controller.held, backend.events) == (False, set(), [])


def test_invalid_gesture_releases_a_drag_even_during_click_lock():
    backend = RecordingBackend()
    controller = InputController(backend, clock=lambda: 10)
    controller.arm(True)
    controller.set_mode(ControlMode.DRAG)
    controller.gesture(GestureEvent.LEFT)
    with pytest.raises(ValueError, match="invalid_input_gesture"):
        controller.gesture(GestureEvent.TOGGLE_PAUSE)
    assert (controller.active, controller.mode, controller.held, backend.events) == (
        False,
        ControlMode.NORMAL,
        set(),
        [("left", True), ("left", False)],
    )


def test_only_paired_left_releases_carry_the_opt_in_tag():
    inputs = []

    def submit(count, pointer, size):
        assert count == 1 and size == ctypes.sizeof(INPUT)
        mouse = ctypes.cast(pointer, ctypes.POINTER(INPUT)).contents.mi
        inputs.append((mouse.dwFlags, mouse.dwExtraInfo))
        return 1

    backend = WindowsInput.__new__(WindowsInput)
    backend.user32 = SimpleNamespace(SendInput=submit)
    backend.click_tags = ClickRunTags(uuid4())
    now = [10.0]
    controller = InputController(backend, clock=lambda: now[0])
    controller.arm(True)
    controller.gesture(GestureEvent.LEFT, path=ClickPath.JEV)
    assert inputs == [(2, 0), (4, backend.click_tags.tag(ClickPath.JEV))]
    now[0] = 11.0
    controller.observe(now[0], True)
    controller.set_mode(ControlMode.DRAG)
    controller.gesture(GestureEvent.LEFT, path=ClickPath.JEV)
    controller.pause()
    assert inputs[2:] == [(2, 0), (4, 0)]
