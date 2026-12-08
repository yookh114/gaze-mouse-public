import numpy as np
import pytest

from gaze_mouse.calibration import CalibrationProfile
from gaze_mouse.core import FrameObservation
from gaze_mouse.session import CalibrationKind, CalibrationSession, DwellSelector
from gaze_mouse.settings import Settings


def test_dwell_only_once_until_exit():
    dwell = DwellSelector()
    assert not dwell.update("start", 1)
    assert dwell.update("start", 2)
    assert not dwell.update("start", 3)
    assert not dwell.update(None, 4)
    assert not dwell.update("start", 5)
    assert dwell.update("start", 6)


def test_calibration_discards_blink_samples():
    session = CalibrationSession(1920, 1080, 0)
    for i in range(30):
        session.feed(FrameObservation(1 + i / 30, 1, (0.1,) * 8, 0.3))
    assert session.samples
    session.feed(FrameObservation(2.1, 1, (0.1,) * 8, 0))
    assert not session.samples
    with pytest.raises(ValueError):
        session.finish()


@pytest.mark.parametrize("kind", list(CalibrationKind))
@pytest.mark.parametrize("assist", [False, True])
def test_completed_one_axis_session_cannot_replace_valid_profile(kind, assist):
    rng = np.random.default_rng(42)
    features = rng.normal(size=(100, 8))
    features[:, 2:4] = features[:, :2]
    targets = np.column_stack([960 + features[:, 0] * 200, 540 + features[:, 1] * 150])
    previous = CalibrationProfile.fit(features, targets, 0, 1920, 1080)
    session = CalibrationSession(1920, 1080, 0, kind=kind, assist=assist)
    predictions = [previous.predict(row) for row in features[:5]]
    timestamp = 1.0
    while session.index < len(session.targets):
        horizontal = session.targets[session.index][0] / 1920
        observation = FrameObservation(timestamp, 1, (horizontal,) * 8, 0.3)
        session.feed(observation)
        timestamp += 1 / 30
    with pytest.raises(ValueError, match="구분되지"):
        session.finish()
    assert [previous.predict(row) for row in features[:5]] == predictions


def test_calibration_assistance_waits_longer_and_collects_more_frames_per_target():
    normal = CalibrationSession(1920, 1080, 0)
    assisted = CalibrationSession(1920, 1080, 0, assist=True)
    for index in range(46):
        observation = FrameObservation(1 + index / 30, 1, (0.1,) * 8, 0.3)
        normal.feed(observation)
        assisted.feed(observation)
    assert normal.index == 1 and assisted.index == 0
    for index in range(46, 75):
        assisted.feed(FrameObservation(1 + index / 30, 1, (0.1,) * 8, 0.3))
    assert assisted.index == 1 and len(assisted.features) > len(normal.features)


def test_new_assistance_setting_roundtrips_and_older_settings_keep_the_default(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{"camera": 2, "wink_click": true}', encoding="utf-8")
    loaded, warning = Settings.load(path)
    assert (loaded, warning) == (Settings(camera=2, wink_click=True), "")
    loaded.calibration_assist = True
    loaded.save(path)
    assert Settings.load(path) == (loaded, "")


@pytest.mark.parametrize("value", [1, "yes", None])
def test_calibration_assistance_setting_rejects_non_boolean_values(value):
    with pytest.raises(ValueError, match="보정 도움"):
        Settings(calibration_assist=value).validate()


def test_settings_roundtrip_no_credentials(tmp_path):
    path = tmp_path / "settings.json"
    settings = Settings(jev_enabled=True, jev_consent=False)
    settings.save(path)
    loaded, warning = Settings.load(path)
    assert not loaded.jev_enabled and not warning
    assert "key" not in path.read_text()


def test_corrupt_settings_preserved(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{"camera": "wrong"}')
    value, warning = Settings.load(path)
    assert value == Settings() and warning
    assert path.read_text() == '{"camera": "wrong"}'
