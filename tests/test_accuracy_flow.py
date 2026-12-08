"""Accuracy mode UI keeps assistance off and does not rewrite calibration files."""

from __future__ import annotations

import json
from dataclasses import asdict
from types import SimpleNamespace

from gaze_mouse import app
from gaze_mouse.accuracy import AccuracyKind, AccuracySession
from gaze_mouse.benchmark import TargetingMethod
from gaze_mouse.calibration import CalibrationProfile
from gaze_mouse.core import FrameObservation
from gaze_mouse.offset_accuracy import OffsetAccuracySession


def _install_profile(window):
    profile = CalibrationProfile(
        camera=0,
        width=window.width_px,
        height=window.height_px,
        mean=[0, 0],
        scale=[1, 1],
        coefficients=[
            [window.width_px / 2, window.height_px / 2],
            [400, 0],
            [0, 300],
            [0, 0],
            [0, 0],
            [0, 0],
        ],
        correction=[[0, 0], [0, 0], [0, 0]],
        degree=2,
    )
    window.profile = profile
    profile.save(window.profile_path)
    window.session_calibrated = True
    return profile


def test_accuracy_button_lists_nine_to_twenty_five_kinds(window):
    window.preparation_toggle.click()
    assert window.accuracy_button.text() == "정확도 측정"
    labels = [action.text() for action in window.accuracy_button.menu().actions()]
    assert labels == [*(kind.label for kind in AccuracyKind), OffsetAccuracySession.label]
    assert [kind.value for kind in AccuracyKind] == [9, 16, 25]


def test_offset_menu_uses_preview_only_and_preserves_profile(window, monkeypatch):
    window.timer.stop()
    _install_profile(window)
    saved = window.profile_path.read_bytes()
    window.load_profile()
    window.latest = FrameObservation(app.time.monotonic(), 1, (0,) * 8, 0.3)
    monkeypatch.setattr(app.QInputDialog, "getMultiLineText", lambda *args: ("모자", True))
    window.accuracy_button.menu().actions()[-1].trigger()
    session = window.accuracy
    assert isinstance(session, OffsetAccuracySession) and session.target_label == "기준점 1/4"
    assert session.advance(session.started + 3)
    window.finish_accuracy()
    assert "기준점" in window.message
    (path,) = (window.directory / "accuracy-reports").glob("*.json")
    assert json.loads(path.read_text(encoding="utf-8"))["anchor_failed"]
    assert window.profile_path.read_bytes() == saved and not window.input.backend.events
    window.preview_only = False
    window.begin_accuracy(compare_offset=True)
    assert window.accuracy is None


def test_preview_shows_how_many_validation_positions_improved(window, monkeypatch):
    window.timer.stop()
    _install_profile(window)
    monkeypatch.setattr(CalibrationProfile, "predict_unclipped", lambda self, f, **kw: f[:2])
    monkeypatch.setattr(app.QInputDialog, "getMultiLineText", lambda *args: ("", True))
    window.latest = FrameObservation(app.time.monotonic(), 1, (0,) * 8, 0.3)
    window.accuracy_button.menu().actions()[-1].trigger()
    session = window.accuracy
    start = session.started
    for i, (x, y) in enumerate(session.targets):
        # Four anchors and five validation points share the bias.
        shift = 90 if i < 9 else 0
        for step in range(60):
            session.feed(
                FrameObservation(start + 3 * i + step / 20, 1, (x + shift, y) + (0,) * 6, 0.3)
            )
        session.advance(start + 3 * (i + 1))
    window.finish_accuracy()
    assert "중앙 오차가 줄어든 지점 5/9개" in window.message
    assert not window.input.backend.events


def test_accuracy_memo_pauses_input_before_the_modal_opens_even_when_cancelled(window, monkeypatch):
    profile = _install_profile(window)
    window.latest = FrameObservation(app.time.monotonic(), 1, (0.0,) * 8, 0.3)
    window.input.arm(True)
    observed = []

    def cancel_memo(*args):
        observed.append(window.input.active)
        return "", False

    monkeypatch.setattr(app.QInputDialog, "getMultiLineText", cancel_memo)
    window.begin_accuracy(AccuracyKind.SPARSE)
    assert observed == [False]
    assert not window.input.active and window.accuracy is None
    assert window.profile is profile


def test_accuracy_memo_blocks_gesture_reactivation_while_open(window, monkeypatch):
    _install_profile(window)
    window.latest = FrameObservation(app.time.monotonic(), 1, (0.0,) * 8, 0.3)
    window.input.arm(True)
    observed = []

    def toggle_during_memo(*args):
        # A mouth-toggle gesture delivered by the dialog's nested event loop.
        window.toggle_control()
        observed.append((window.input_dialog_open, window.input.active))
        return "", False

    monkeypatch.setattr(app.QInputDialog, "getMultiLineText", toggle_during_memo)
    window.begin_accuracy(AccuracyKind.SPARSE)
    assert observed == [(True, False)]
    assert not window.input.active and not window.input_dialog_open
    assert window.accuracy is None and not window.input.backend.events


def test_accuracy_mode_disables_zoom_snap_jev_click_and_preserves_calibration(window, monkeypatch):
    window.timer.stop()
    window.hide()
    window.targeting = TargetingMethod.SEMANTIC
    profile = _install_profile(window)
    saved = window.profile_path.read_bytes()
    original = asdict(profile)
    clock = [20.0]
    window.input.clock = lambda: clock[0]
    monkeypatch.setattr(app, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(
        app.QInputDialog,
        "getMultiLineText",
        lambda *args, **kwargs: ("lab · 60cm", True),
    )
    semantic = []
    monkeypatch.setattr(window, "semantic_tick", semantic.append)
    zoom = []
    monkeypatch.setattr(window, "open_zoom", lambda: zoom.append("zoom"))
    window.input.arm(True)
    window.latest = FrameObservation(20.0, 1, (0.0,) * 8, 0.3)
    window.begin_accuracy(AccuracyKind.SPARSE)
    assert window.accuracy is not None
    assert window.overlay.accuracy is window.accuracy
    assert not window.input.active
    assert window.accuracy.assistance == {
        "zoom": False,
        "snap": False,
        "jev": False,
        "click": False,
    }
    assert window.accuracy.environment_memo == "lab · 60cm"
    window.refresh_control_ui()
    assert not window.zoom_button.isEnabled()
    features = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.14)
    for step in range(40):
        clock[0] = 20 + step / 30
        window.on_observation(FrameObservation(clock[0], 1, features, 0.3))
    assert window.accuracy is not None
    assert semantic == []
    assert zoom == []
    assert not any(event[0] in ("left", "right") for event in window.input.backend.events)
    assert window.overlay.zoom_source is None
    assert asdict(profile) == original
    assert window.profile_path.read_bytes() == saved
    window.cancel_accuracy()
    assert window.accuracy is None
    assert window.overlay.accuracy is None


def test_native_accuracy_requires_session_calibration(window, monkeypatch):
    window.preparation_toggle.click()
    window.preview_only = False
    monkeypatch.setattr(
        app.QInputDialog,
        "getMultiLineText",
        lambda *args, **kwargs: ("", True),
    )
    window.profile = _install_profile(window)
    window.session_calibrated = False
    window.latest = FrameObservation(app.time.monotonic(), 1, (0,) * 8, 0.3)
    window.begin_accuracy(AccuracyKind.SPARSE)
    assert window.accuracy is None
    assert "보정" in window.message


def test_preview_can_measure_reloaded_profile_without_qualifying_it_for_control(
    window, monkeypatch
):
    window.timer.stop()
    profile = _install_profile(window)
    saved = window.profile_path.read_bytes()
    window.load_profile()
    assert window.profile == profile
    assert not window.session_calibrated
    window.latest = FrameObservation(app.time.monotonic(), 1, (0.0,) * 8, 0.3)
    monkeypatch.setattr(app.QInputDialog, "getMultiLineText", lambda *args: ("머리 고정", True))
    window.refresh_control_ui()
    assert window.accuracy_button.isEnabled()

    window.begin_accuracy(AccuracyKind.SPARSE)

    assert window.accuracy is not None
    assert not window.input.active and not window.input.backend.events
    assert not window.session_calibrated
    assert window.profile_path.read_bytes() == saved
    window.cancel_accuracy()


def test_cancel_saves_partial_samples_even_before_first_target_finishes(window):
    window.timer.stop()
    profile = _install_profile(window)
    session = AccuracySession(window.width_px, window.height_px, 0, profile)
    session.advance(10)
    for step in range(40):
        session.feed(FrameObservation(10 + step / 30, 1, (0.0,) * 7 + (0.14,), 0.3))
    window.accuracy = window.overlay.accuracy = session
    window.cancel_accuracy(save_partial=True)
    reports = list((window.directory / "accuracy-reports").glob("*.json"))
    assert len(reports) == 1
    report = json.loads(reports[0].read_text(encoding="utf-8"))
    assert report["aborted"] and report["completed_points"] == 0
    assert report["metrics_include_unfinished_point"]
    assert window.accuracy is None and window.overlay.accuracy is None
    assert window.overlay.point is None


def test_tick_advances_measurement_while_camera_has_no_observations(window, monkeypatch):
    window.timer.stop()
    profile = _install_profile(window)
    session = AccuracySession(window.width_px, window.height_px, 0, profile)
    session.advance(10)
    window.accuracy = window.overlay.accuracy = session
    monkeypatch.setattr(app, "time", SimpleNamespace(monotonic=lambda: 13.0))
    window.tick()
    assert session.index == 1
    assert window.accuracy is session
    assert not window.input.active


def test_delayed_frame_cannot_hide_a_newer_measurement_frame_in_same_delivery_batch(
    window, monkeypatch
):
    window.timer.stop()
    session = AccuracySession(window.width_px, window.height_px, 0, _install_profile(window))
    window.accuracy = window.overlay.accuracy = session
    session.advance(10.0)
    monkeypatch.setattr(app, "time", SimpleNamespace(monotonic=lambda: 10.60))
    features = (0.0,) * 7 + (0.14,)
    window.on_observation(FrameObservation(10.10, 1, features, 0.3))
    window.on_observation(FrameObservation(10.52, 1, features, 0.3))
    window.on_observation(FrameObservation(10.56, 1, features, 0.3))
    window.on_observation(FrameObservation(10.60, 1, features, 0.3))
    assert session.blink_recovery.open_samples == 3 and session.blink_recovery.recovering
    monkeypatch.setattr(app, "time", SimpleNamespace(monotonic=lambda: 10.63))
    window.on_observation(FrameObservation(10.63, 1, features, 0.3))
    assert session.report()["tracking"]["accepted_accuracy_samples"] == 1
