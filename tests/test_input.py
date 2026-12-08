import ctypes

import pytest

from gaze_mouse.core import ControlMode, GestureEvent
from gaze_mouse.input import INPUT, InputController, RecordingBackend


def controller():
    now = [10.0]
    backend = RecordingBackend()
    engine = InputController(backend, clock=lambda: now[0])
    return engine, backend, now


def test_default_paused_never_injects():
    engine, backend, _ = controller()
    engine.move((100, 200))
    engine.gesture(GestureEvent.LEFT)
    assert backend.events == []


def test_click_and_one_shot_double():
    engine, backend, now = controller()
    engine.arm(True)
    engine.set_mode(ControlMode.DOUBLE)
    engine.gesture(GestureEvent.LEFT)
    now[0] += 0.6
    engine.observe(now[0], True)
    engine.gesture(GestureEvent.RIGHT)
    assert backend.events == [("left", True), ("left", False)] * 2 + [
        ("right", True),
        ("right", False),
    ]
    assert engine.mode == ControlMode.NORMAL


def test_drag_released_on_loss():
    engine, backend, _ = controller()
    engine.arm(True)
    engine.set_mode(ControlMode.DRAG)
    engine.gesture(GestureEvent.LEFT)
    engine.observe(10, False)
    engine.gesture(GestureEvent.LEFT)
    assert backend.events == [("left", True), ("left", False)]
    assert not engine.active and not engine.dragging


def test_watchdog_releases_without_ui():
    engine, backend, now = controller()
    engine.arm(True)
    engine.set_mode(ControlMode.DRAG)
    engine.gesture(GestureEvent.LEFT)
    now[0] += 0.3
    engine.tick_watchdog()
    engine.move((50, 50))
    assert backend.events == [("left", True), ("left", False)]


def test_scroll_dead_zone_and_exit():
    engine, backend, _ = controller()
    engine.arm(True)
    engine.set_mode(ControlMode.SCROLL)
    engine.scroll(500, 1000)
    engine.scroll(900, 1000)
    engine.gesture(GestureEvent.LEFT)
    assert backend.events == [("wheel", -120)]
    assert engine.mode == ControlMode.NORMAL


def test_native_input_layout():
    assert ctypes.sizeof(INPUT) == (40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28)


@pytest.mark.parametrize("mode", [ControlMode.NORMAL, ControlMode.DOUBLE, ControlMode.DRAG])
def test_unreleased_button_blocks_rearming_and_new_input_until_release_succeeds(mode):
    class Backend(RecordingBackend):
        release_blocked = True

        def button(self, button, down):
            if not down and self.release_blocked:
                raise OSError("synthetic button release blocked")
            super().button(button, down)

    backend = Backend()
    now = [10.0]
    engine = InputController(backend, clock=lambda: now[0])
    assert engine.arm(True)
    engine.set_mode(mode)
    if mode is ControlMode.DRAG:
        engine.gesture(GestureEvent.LEFT)
        engine.pause()
    else:
        with pytest.raises(OSError, match="synthetic button release blocked"):
            engine.gesture(GestureEvent.LEFT)

    assert not engine.arm(True)
    engine.move((100, 200))
    engine.gesture(GestureEvent.RIGHT)
    engine.scroll(900, 1000)
    assert (engine.active, engine.held, backend.events) == (
        False,
        {"left"},
        [("left", True)],
    )
    assert engine.error == "synthetic button release blocked"

    backend.release_blocked = False
    now[0] += 0.6
    assert engine.arm(True)
    engine.move((100, 200))
    engine.gesture(GestureEvent.RIGHT)
    assert (engine.active, engine.dragging, engine.held, engine.error, backend.events) == (
        True,
        False,
        set(),
        "",
        [("left", True), ("left", False), ("move", 100, 200), ("right", True), ("right", False)],
    )


def test_rearming_an_active_drag_does_not_interrupt_its_held_button():
    engine, backend, _ = controller()
    assert engine.arm(True)
    engine.set_mode(ControlMode.DRAG)
    engine.gesture(GestureEvent.LEFT)
    assert engine.arm(True)
    assert (engine.active, engine.dragging, engine.held, backend.events) == (
        True,
        True,
        {"left"},
        [("left", True)],
    )
    engine.pause()
    assert backend.events == [("left", True), ("left", False)]


def test_closed_controller_cannot_be_rearmed_without_a_running_watchdog():
    engine, backend, _ = controller()
    assert engine.arm(True)
    engine.close()
    assert not engine.arm(True)
    engine.move((100, 200))
    engine.gesture(GestureEvent.LEFT)
    assert (engine.active, engine.held, backend.events) == (False, set(), [])


@pytest.mark.parametrize(
    "action,expected_events,expected_held",
    [
        ("move", [("left", True), ("left", False)], set()),
        ("mode", [("left", True)], {"left"}),
        ("click_down", [("left", False)], set()),
        ("click_up", [("left", True)], {"left"}),
        ("drag_down", [("left", False)], set()),
        ("drag_up", [("left", True)], {"left"}),
        ("wheel", [], set()),
    ],
)
def test_backend_error_stops_input_and_requires_explicit_resume(
    action, expected_events, expected_held
):
    class Backend(RecordingBackend):
        blocked = False
        failure = OSError("synthetic input failure")

        def move(self, x, y):
            if self.blocked and action == "move":
                raise self.failure
            super().move(x, y)

        def button(self, name, down):
            if self.blocked and (
                (down and action in {"click_down", "drag_down"})
                or (not down and action in {"mode", "click_up", "drag_up"})
            ):
                raise self.failure
            super().button(name, down)

        def wheel(self, amount):
            if self.blocked and action == "wheel":
                raise self.failure
            super().wheel(amount)

    backend = Backend()
    now = [10.0]
    engine = InputController(backend, clock=lambda: now[0])
    assert engine.arm(True)
    if action in {"move", "mode", "drag_up"}:
        engine.set_mode(ControlMode.DRAG)
        engine.gesture(GestureEvent.LEFT)
    elif action == "drag_down":
        engine.set_mode(ControlMode.DRAG)
    elif action == "wheel":
        engine.set_mode(ControlMode.SCROLL)
    now[0] += 0.6
    engine.observe(now[0], True)
    backend.blocked = True
    with pytest.raises(OSError) as error:
        if action == "move":
            engine.move((100, 200))
        elif action == "mode":
            engine.set_mode(ControlMode.SCROLL)
        elif action == "wheel":
            engine.scroll(900, 1000)
        else:
            engine.gesture(GestureEvent.LEFT)
    assert error.value is backend.failure
    assert (engine.active, engine.mode, engine.held, engine.error, backend.events) == (
        False,
        ControlMode.NORMAL,
        expected_held,
        str(backend.failure),
        expected_events,
    )
    engine.observe(now[0], True)
    engine.move((300, 400))
    engine.gesture(GestureEvent.RIGHT)
    engine.scroll(900, 1000)
    assert backend.events == expected_events
    backend.blocked = False
    engine.tick_watchdog()
    assert (engine.active, engine.dragging, engine.held) == (False, False, set())
    assert engine.arm(True)
    engine.gesture(GestureEvent.LEFT)
    assert backend.events[-2:] == [("left", True), ("left", False)]
    assert engine.error == ""


def test_input_failure_preserves_original_error_when_release_also_fails():
    class Backend(RecordingBackend):
        primary = OSError("synthetic move failure")
        secondary = OSError("synthetic release failure")

        def move(self, x, y):
            raise self.primary

        def button(self, name, down):
            if not down:
                raise self.secondary
            super().button(name, down)

    backend = Backend()
    engine = InputController(backend, clock=lambda: 10)
    engine.arm(True)
    engine.set_mode(ControlMode.DRAG)
    engine.gesture(GestureEvent.LEFT)
    with pytest.raises(OSError) as error:
        engine.move((100, 200))
    assert error.value is backend.primary
    assert (engine.active, engine.mode, engine.held, backend.events) == (
        False,
        ControlMode.NORMAL,
        {"left"},
        [("left", True)],
    )
