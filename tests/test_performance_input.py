import pytest

from gaze_mouse.benchmark import TargetingMethod
from gaze_mouse.core import ControlMode, GestureEvent
from gaze_mouse.input import InputController, RecordingBackend
from gaze_mouse.performance import MovementKind, PerformanceBackend, PerformanceRecorder


def test_complete_reading_window_requires_fresh_tracking_through_the_end():
    now = [10.0]
    meter = PerformanceRecorder(PerformanceBackend.PREVIEW, TargetingMethod.DIRECT, duration=600)
    controller = InputController(RecordingBackend(), clock=lambda: now[0], performance=meter)
    controller.arm(True)
    controller.observe(9.98, True)
    controller.start_performance(9.98)
    for step in range(1, 6000):
        now[0] = 10 + step / 10
        controller.observe(now[0] - 0.02, True)
    now[0] = 610.0
    controller.pause()  # Ends as the user finishes reading.
    report = meter.report(now[0])
    assert report["window_complete"]
    assert report["input_tracking_continuity"] == {
        "seconds_from_window_start": 600.0,
        "full_window": True,
    }
    assert not any(row["attempted"] for row in report["button_down"].values())


@pytest.mark.parametrize(
    "interruption, expected",
    [
        ("invalid_frame", 0.1),
        ("watchdog", 0.23),
        ("fresh_frame_arrives_after_gap", 0.23),
        ("manual_pause", 0.1),
    ],
)
def test_full_duration_with_no_clicks_cannot_hide_a_tracking_interruption(interruption, expected):
    now = [10.0]
    meter = PerformanceRecorder(PerformanceBackend.PREVIEW, TargetingMethod.DIRECT, duration=1)
    controller = InputController(RecordingBackend(), clock=lambda: now[0], performance=meter)
    controller.arm(True)
    controller.observe(9.98, True)
    controller.start_performance(9.98)
    now[0] = 10.1
    if interruption == "invalid_frame":
        controller.observe(10.08, False)
    elif interruption == "manual_pause":
        controller.pause()
    elif interruption == "watchdog":
        now[0] = 10.3
        controller.tick_watchdog()
    else:
        now[0] = 10.3
        controller.observe(10.28, True)
    controller.arm(True)
    for step in range(3, 11):
        now[0] = 10 + step / 10
        controller.observe(now[0] - 0.02, True)
        controller.start_performance(now[0] - 0.02)
    report = meter.report(11)
    assert report["window_complete"]
    assert report["input_tracking_continuity"] == {
        "seconds_from_window_start": expected,
        "full_window": False,
    }
    assert not any(row["attempted"] for row in report["button_down"].values())


def test_measurement_finishes_after_backend_return_and_keeps_watchdog():
    now = [10.0]
    meter = PerformanceRecorder(PerformanceBackend.PREVIEW, TargetingMethod.DIRECT, duration=1)
    meter.start(10)

    class Backend(RecordingBackend):
        def move(self, x, y):
            now[0] += 0.05
            super().move(x, y)

    backend = Backend()
    controller = InputController(backend, clock=lambda: now[0], performance=meter)
    controller.move((100, 200))
    assert meter.report(10)["movement_submissions"]["direct"] == 0
    controller.arm(True)
    controller.observe(9.98, True)
    controller.move((100, 200), source_timestamp=9.98)
    report = meter.report(10.05)
    assert report["source_to_input_submission"]["direct"]["median_ms"] == 70
    now[0] = 10.4
    controller.move((300, 400), kind=MovementKind.MAGNIFIED)
    assert backend.events == [("move", 100, 200)]
    assert not controller.active
    assert meter.report(11)["movement_submissions"]["magnified"] == 0


def test_submission_failure_is_counted_but_original_os_error_is_preserved():
    now = [10.0]
    meter = PerformanceRecorder(PerformanceBackend.PREVIEW, TargetingMethod.DIRECT, duration=1)
    meter.start(10)

    class Backend(RecordingBackend):
        def move(self, x, y):
            meter.camera_observation(10, 10.1, usable=True)
            now[0] = 10.2
            raise OSError("blocked test backend")

    controller = InputController(Backend(), clock=lambda: now[0], performance=meter)
    controller.arm(True)
    with pytest.raises(OSError, match="blocked test backend"):
        controller.move((100, 100))
    assert not controller.active
    controller.observe(now[0], True)
    controller.move((200, 200))
    assert not controller.active
    report = meter.report(11)
    assert report["input_submission_errors"] == 1
    assert report["movement_submissions"]["direct"] == 0
    assert report["source_to_input_submission"]["direct"]["median_ms"] is None


def test_button_counts_include_both_double_click_presses_and_a_drag_start():
    now = [1.0]
    meter = PerformanceRecorder(PerformanceBackend.PREVIEW, TargetingMethod.DIRECT, duration=5)
    backend = RecordingBackend()
    controller = InputController(backend, clock=lambda: now[0], performance=meter)
    controller.arm(True)
    controller.gesture(GestureEvent.LEFT)
    meter.start(2)

    now[0] = 2
    controller.observe(2, True)
    controller.set_mode(ControlMode.DOUBLE)
    controller.gesture(GestureEvent.LEFT)
    controller.gesture(GestureEvent.RIGHT)  # Suppressed inside the click lock.
    now[0] = 3
    controller.observe(3, True)
    controller.set_mode(ControlMode.DRAG)
    controller.gesture(GestureEvent.LEFT)
    controller.pause()  # Releases the drag without creating a new press.
    now[0] = 4
    controller.arm(True)
    controller.set_mode(ControlMode.SCROLL)
    controller.gesture(GestureEvent.RIGHT)  # Changes mode without a press.
    controller.gesture(GestureEvent.RIGHT)
    now[0] = 8
    controller.observe(8, True)
    controller.gesture(GestureEvent.RIGHT)

    assert sum(event == ("left", True) for event in backend.events) == 4
    assert sum(event == ("right", True) for event in backend.events) == 2
    assert meter.report(8)["button_down"] == {
        "left": {"attempted": 3, "submitted": 3},
        "right": {"attempted": 1, "submitted": 1},
    }


def test_partial_double_click_preserves_successful_press_and_reports_second_failure():
    meter = PerformanceRecorder(PerformanceBackend.PREVIEW, TargetingMethod.DIRECT, duration=1)
    meter.start(10)

    class Backend(RecordingBackend):
        def button(self, button, down):
            if down and (button, True) in self.events:
                raise OSError("button blocked")
            super().button(button, down)

    backend = Backend()
    controller = InputController(backend, clock=lambda: 10, performance=meter)
    controller.arm(True)
    controller.set_mode(ControlMode.DOUBLE)
    with pytest.raises(OSError, match="button blocked"):
        controller.gesture(GestureEvent.LEFT)

    assert backend.events == [("left", True), ("left", False), ("left", False)]
    assert not controller.active and not controller.held
    assert meter.report(11)["button_down"] == {
        "left": {"attempted": 2, "submitted": 1},
        "right": {"attempted": 0, "submitted": 0},
    }
