import time

import numpy as np
import pytest

from gaze_mouse.core import FrameObservation
from gaze_mouse.session import CalibrationKind, CalibrationPhase, CalibrationSession


def complete_session(session):
    timestamp = 1.0
    while session.index < len(session.targets):
        x, y = session.targets[session.index]
        eye = (x / session.width, y / session.height)
        session.feed(FrameObservation(timestamp, 1, (*eye, *eye, 0, 0, 0, 0.2), 0.3))
        timestamp += 1 / 30


@pytest.mark.parametrize("kind", list(CalibrationKind))
def test_calibration_collects_every_distinct_target_and_refits(kind):
    session = CalibrationSession(1920, 1080, 0, kind=kind)
    assert len(session.targets) == len(set(session.targets)) == kind.value
    with pytest.raises(ValueError, match="완료"):
        session.finish()
    complete_session(session)
    profile = session.finish()
    for x, y in session.targets:
        eye = (x / session.width, y / session.height)
        assert np.linalg.norm(np.array(profile.predict((*eye, *eye, 0, 0, 0, 0.2))) - [x, y]) < 3
    assert profile.correction == [[0, 0], [0, 0], [0, 0]]


def test_precision_targets_cover_screen_in_five_rows_and_columns():
    session = CalibrationSession(1920, 1080, 0, kind=CalibrationKind.PRECISION)
    xs = sorted({x for x, _ in session.targets})
    ys = sorted({y for _, y in session.targets})
    assert len(xs) == len(ys) == 5
    assert set(session.targets) == {(x, y) for x in xs for y in ys}
    assert (1919 / 2, 1079 / 2) in session.targets
    assert np.allclose([xs[0], xs[-1], ys[0], ys[-1]], [191.9, 1727.1, 107.9, 971.1])


def test_failed_precision_region_retakes_nearest_point_and_checks_fresh_targets(window):
    width, height = window.width_px, window.height_px
    session = CalibrationSession(width, height, 0, kind=CalibrationKind.PRECISION)
    window.calibration = window.overlay.calibration = session
    original_targets = set(session.targets)
    timestamp = 1.0

    def collect_phase(phase, *, offset=False):
        nonlocal timestamp
        while session.phase is phase:
            x, y = session.targets[session.index]
            miss = 120 if offset and session.index == 0 else 0
            eye = ((x + miss) / width, y / height)
            session.feed(FrameObservation(timestamp, 1, (*eye, *eye, 0, 0, 0, 0.2), 0.3))
            timestamp += 1 / 30

    collect_phase(CalibrationPhase.COLLECT)
    assert session.phase is CalibrationPhase.VERIFY and not window.profile_path.exists()
    first_verification = set(session.targets)
    assert first_verification.isdisjoint(original_targets)
    with pytest.raises(ValueError, match="별도 지점 확인"):
        session.finish()
    stored = list(session.labels)
    collect_phase(CalibrationPhase.VERIFY, offset=True)
    assert session.phase is CalibrationPhase.RETAKE
    assert len(session.targets) == 1 and session.targets[0] in original_targets
    assert session.labels == stored  # Predictions from verification cannot train the model.
    collect_phase(CalibrationPhase.RETAKE)
    assert set(session.targets).isdisjoint(first_verification | original_targets)
    collect_phase(CalibrationPhase.VERIFY, offset=True)
    window.finish_calibration()
    assert "오차가 컸습니다" in window.message
    assert not window.profile_path.exists() and not window.input.active


def test_saved_profile_does_not_bypass_first_startup_eighteen_points(window):
    previous = CalibrationSession(window.width_px, window.height_px, 0, kind=CalibrationKind.MANUAL)
    complete_session(previous)
    previous.finish().save(window.profile_path)
    window.load_profile()
    assert window.profile is not None and not window.session_calibrated
    window.latest = FrameObservation(time.monotonic(), 1, (0.1,) * 8, 0.3)
    window.activate_primary_action()
    assert window.calibration.kind is CalibrationKind.STARTUP
    assert len(window.calibration.targets) == 18
    assert not window.input.active and not window.input.backend.events


def test_completed_startup_stays_paused_and_pause_resume_does_not_repeat_it(window):
    window.latest = FrameObservation(time.monotonic(), 1, (0.1,) * 8, 0.3)
    window.activate_primary_action()
    complete_session(window.calibration)
    window.finish_calibration()
    assert window.session_calibrated and window.calibration is None
    assert not window.input.active and not window.input.backend.events
    for _ in range(2):
        window.latest = FrameObservation(time.monotonic(), 1, (0.1,) * 8, 0.3)
        window.toggle_control()
        assert window.input.active and window.calibration is None
        window.pause()
    assert not window.input.backend.events


@pytest.mark.parametrize("kind", [CalibrationKind.MANUAL, CalibrationKind.PRECISION])
def test_optional_calibration_can_replace_current_session_without_another_eighteen(window, kind):
    window.latest = FrameObservation(time.monotonic(), 1, (0.1,) * 8, 0.3)
    next(button for button in window.calibration_buttons if button.text() == kind.label).click()
    assert window.calibration.kind is kind
    assert len(window.calibration.targets) == kind.value
    complete_session(window.calibration)
    window.finish_calibration()
    window.latest = FrameObservation(time.monotonic(), 1, (0.1,) * 8, 0.3)
    window.toggle_control()
    assert window.input.active and window.calibration is None
    assert not window.input.backend.events


def test_cancelled_startup_keeps_saved_profile_and_requires_eighteen_on_retry(window):
    previous = CalibrationSession(window.width_px, window.height_px, 0, kind=CalibrationKind.MANUAL)
    complete_session(previous)
    previous.finish().save(window.profile_path)
    window.load_profile()
    original = window.profile_path.read_bytes()
    window.latest = FrameObservation(time.monotonic(), 1, (0.1,) * 8, 0.3)
    window.activate_primary_action()
    window.toggle_control()
    assert not window.session_calibrated and window.calibration is None
    assert window.profile_path.read_bytes() == original
    window.activate_primary_action()
    assert window.calibration.kind is CalibrationKind.STARTUP
    assert not window.input.active and not window.input.backend.events


def test_quick_calibration_action_is_removed(window):
    from PySide6.QtWidgets import QPushButton

    assert [button.text() for button in window.calibration_buttons] == [
        "9점 보정",
        "정밀 보정 · 25점",
    ]
    assert not any("빠른" in button.text() for button in window.findChildren(QPushButton))


@pytest.mark.parametrize("kind", [5, True])
def test_removed_five_point_and_boolean_modes_are_not_accepted(kind):
    with pytest.raises(ValueError, match="보정 방식"):
        CalibrationSession(1920, 1080, 0, kind=kind)


@pytest.mark.parametrize(
    ("kind", "collected"), [(CalibrationKind.STARTUP, 9), (CalibrationKind.PRECISION, 18)]
)
def test_calibration_does_not_finish_before_every_target(kind, collected):
    session = CalibrationSession(1920, 1080, 0, kind=kind)
    timestamp = 1.0
    while session.index < collected:
        x, y = session.targets[session.index]
        eye = (x / session.width, y / session.height)
        assert not session.feed(FrameObservation(timestamp, 1, (*eye, *eye, 0, 0, 0, 0.2), 0.3))
        timestamp += 1 / 30
    with pytest.raises(ValueError, match="완료"):
        session.finish()


def test_cancelled_precision_calibration_keeps_previous_profile_and_pauses_input(window):
    previous = CalibrationSession(window.width_px, window.height_px, 0, kind=CalibrationKind.MANUAL)
    complete_session(previous)
    previous.finish().save(window.profile_path)
    window.load_profile()
    original = window.profile_path.read_bytes()
    window.session_calibrated = True
    window.latest = FrameObservation(time.monotonic(), 1, (0.1,) * 8, 0.3)
    window.toggle_control()
    assert window.input.active
    window.begin_calibration(CalibrationKind.PRECISION)
    assert not window.input.active
    window.toggle_control()
    assert window.profile_path.read_bytes() == original
    assert window.session_calibrated and window.calibration is None
    assert not window.input.active and not window.input.backend.events
