import pytest

from gaze_mouse.core import FrameObservation, GestureDetector, GestureEvent
from gaze_mouse.settings import Settings


def gestures(segments, *, enabled=True):
    detector = GestureDetector(wink_enabled=enabled)
    events, now = [], 1.0
    for duration, left, right, confidence in segments:
        for _ in range(round(duration / 0.02)):
            now += 0.02
            events.extend(
                detector.update(
                    FrameObservation(now, confidence, (), max(left, right), 0, left, right)
                )
            )
    return events


OPEN = (0.2, 0.3, 0.3, 1)
REST = (0.8, 0.3, 0.3, 1)


@pytest.mark.parametrize(
    "left,right,event", [(0.05, 0.3, GestureEvent.LEFT), (0.3, 0.05, GestureEvent.RIGHT)]
)
def test_anatomical_wink_click(left, right, event):
    assert gestures([OPEN, (0.2, left, right, 1), REST]) == [event]


def test_disabled_wink_does_not_click():
    assert gestures([OPEN, (0.2, 0.05, 0.3, 1), REST], enabled=False) == []


def test_existing_double_blink_preserved_with_wink_enabled():
    blink = (0.16, 0.05, 0.05, 1)
    assert gestures([OPEN, blink, OPEN, blink, REST]) == [GestureEvent.LEFT]


def test_existing_long_closure_preserved_with_wink_enabled():
    assert gestures([OPEN, (1.3, 0.05, 0.05, 1), REST]) == [GestureEvent.RIGHT]


def test_asynchronous_bilateral_blink_not_wink():
    assert (
        gestures([OPEN, (0.04, 0.05, 0.3, 1), (0.16, 0.05, 0.05, 1), (0.04, 0.3, 0.05, 1), REST])
        == []
    )


def test_winks_do_not_count_as_double_blink():
    assert gestures([OPEN, (0.2, 0.05, 0.3, 1), REST, (0.2, 0.3, 0.05, 1), REST]) == [
        GestureEvent.LEFT,
        GestureEvent.RIGHT,
    ]


def test_loss_cancels_wink():
    assert gestures([OPEN, (0.2, 0.05, 0.3, 1), (0.1, 0.05, 0.3, 0), REST]) == []


@pytest.mark.parametrize("duration", [0.04, 1.2])
def test_unintentional_or_excessively_long_wink_ignored(duration):
    assert gestures([OPEN, (duration, 0.05, 0.3, 1), REST]) == []


def test_settings_backward_compatible(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{"version": 1, "camera": 0}')
    settings, warning = Settings.load(path)
    assert not warning and not settings.wink_click
    settings.wink_click = True
    settings.save(path)
    assert Settings.load(path)[0].wink_click
