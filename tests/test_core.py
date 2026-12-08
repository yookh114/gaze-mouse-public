import pytest

from gaze_mouse.core import FrameObservation, GestureDetector, GestureEvent, OneEuroFilter


def run_segments(segments):
    detector = GestureDetector()
    events = []
    t = 1.0
    for duration, eye, mouth, confidence in segments:
        for _ in range(round(duration / 0.02)):
            t += 0.02
            events.extend(detector.update(FrameObservation(t, confidence, (), eye, mouth)))
    return events


def test_single_blink_is_not_click():
    assert run_segments([(0.1, 1, 0, 1), (0.16, 0, 0, 1), (1, 1, 0, 1)]) == []


def test_two_blinks_click_once():
    assert run_segments(
        [(0.1, 1, 0, 1), (0.16, 0, 0, 1), (0.16, 1, 0, 1), (0.16, 0, 0, 1), (1, 1, 0, 1)]
    ) == [GestureEvent.LEFT]


def test_long_closure_cancels_left():
    assert run_segments([(0.16, 0, 0, 1), (0.1, 1, 0, 1), (1.3, 0, 0, 1), (1, 1, 0, 1)]) == [
        GestureEvent.RIGHT
    ]


def test_loss_does_not_complete_blink():
    assert (
        run_segments(
            [(0.16, 0, 0, 1), (0.1, 1, 0, 1), (0.16, 0, 0, 1), (0.1, 0, 0, 0), (1, 1, 0, 1)]
        )
        == []
    )


def test_mouth_toggle_latched_until_release():
    assert (
        run_segments([(2, 1, 1, 1), (0.1, 1, 0, 1), (1.2, 1, 1, 1)])
        == [GestureEvent.TOGGLE_PAUSE] * 2
    )


def test_filter_smooths_and_recovers_after_gap():
    f = OneEuroFilter()
    assert f.update(0, 1) == 0
    assert 0 < f.update(10, 1.03) < 10
    assert f.update(100, 2) == 100


@pytest.mark.parametrize("duration", [0.02, 0.6])
def test_invalid_closure_not_a_click(duration):
    assert run_segments([(duration, 0, 0, 1), (1, 1, 0, 1)]) == []
