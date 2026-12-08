import json

import numpy as np
import pytest

from gaze_mouse.calibration import CalibrationProfile, EyeSelection


def training():
    rng = np.random.default_rng(42)
    features = rng.normal(size=(150, 8))
    features[:, 2:4] = features[:, :2] + rng.normal(0, 0.0001, size=(150, 2))
    targets = np.column_stack([500 + features[:, 0] * 100, 400 + features[:, 1] * 100])
    return features, targets


def test_regression_roundtrip_and_holdout(tmp_path):
    x, y = training()
    profile = CalibrationProfile.fit(x[:120], y[:120], 0, 1920, 1080)
    path = tmp_path / "profile.json"
    profile.save(path)
    loaded = CalibrationProfile.load(path, 0, 1920, 1080)
    predicted = np.array([loaded.predict(row) for row in x[120:]])
    assert np.linalg.norm(predicted - y[120:], axis=1).mean() < 2
    assert loaded == profile


def test_changed_screen_requires_calibration(tmp_path):
    x, y = training()
    path = tmp_path / "profile.json"
    CalibrationProfile.fit(x, y, 0, 1920, 1080).save(path)
    with pytest.raises(ValueError):
        CalibrationProfile.load(path, 0, 1280, 720)


def test_corrupt_profile_rejected(tmp_path):
    x, y = training()
    path = tmp_path / "profile.json"
    CalibrationProfile.fit(x, y, 0, 1920, 1080).save(path)
    data = json.loads(path.read_text())
    data["scale"][0] = 0
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        CalibrationProfile.load(path, 0, 1920, 1080)


def test_legacy_unstable_calibration_requires_new_fit_without_rewriting_it(tmp_path):
    x, y = training()
    path = tmp_path / "profile.json"
    profile = CalibrationProfile.fit(x, y, 0, 1920, 1080)
    profile.version = 1
    profile.save(path)
    original = path.read_bytes()
    with pytest.raises(ValueError, match="9점 보정"):
        CalibrationProfile.load(path, 0, 1920, 1080)
    assert path.read_bytes() == original


def test_fixed_eye_prediction_does_not_follow_pose_or_face_scale_noise():
    rng = np.random.default_rng(71)
    axes = np.array([(x, y) for y in (-0.1, 0, 0.1) for x in (-0.15, 0, 0.15)])
    eyes = np.repeat(axes, 20, axis=0)
    features = rng.normal(0, 0.0003, size=(180, 8))
    features[:, :2] += eyes
    features[:, 2:4] += eyes
    features[:, 4:] += np.repeat(rng.normal(0, 0.002, size=(9, 4)), 20, axis=0)
    targets = np.repeat(axes * [6000, 4500] + [1280, 800], 20, axis=0)
    profile = CalibrationProfile.fit(features, targets, 0, 2560, 1600)
    fixed = np.array([0.03, 0.01, 0.03, 0.01, 0, 0, 0, 0.2])
    expected = profile.predict(fixed)
    for _ in range(50):
        changed = fixed.copy()
        changed[4:] += rng.normal(0, 0.01, 4)
        assert profile.predict(changed) == expected
    assert np.linalg.norm(np.array(expected) - [1460, 845]) < 15


def test_calibration_rejects_a_non_predictive_target_sequence():
    rng = np.random.default_rng(19)
    axes = np.array([(x, y) for y in (-0.1, 0, 0.1) for x in (-0.15, 0, 0.15)])
    features = np.zeros((90, 8))
    features[:, :4] = rng.normal(0, 0.001, size=(90, 4))
    targets = np.repeat(axes * [6000, 4500] + [1280, 800], 10, axis=0)
    with pytest.raises(ValueError, match="예측이 불안정"):
        CalibrationProfile.fit(features, targets, 0, 2560, 1600)


def test_one_bad_fixation_cannot_hide_behind_a_good_median():
    axes = np.array([(x, y) for y in (-0.1, 0, 0.1) for x in (-0.15, 0, 0.15)])
    features = np.zeros((90, 8))
    features[:, :2] = features[:, 2:4] = np.repeat(axes, 10, axis=0)
    targets = axes * [6000, 4500] + [1280, 800]
    targets[4, 0] += 700
    with pytest.raises(ValueError, match="예측이 불안정"):
        CalibrationProfile.fit(features, np.repeat(targets, 10, axis=0), 0, 2560, 1600)


@pytest.mark.parametrize("distinct_observations", [1, 2])
def test_initial_calibration_rejects_indistinguishable_targets(distinct_observations):
    targets = np.array([(x, y) for y in (130, 540, 950) for x in (230, 960, 1690)])
    features = np.zeros((90, 8))
    if distinct_observations == 2:
        features[45:, 0] = 0.1
    with pytest.raises(ValueError, match="구분되지"):
        CalibrationProfile.fit(features, np.repeat(targets, 10, axis=0), 0, 1920, 1080)


def test_calibration_accepts_two_informative_eye_axes_with_stationary_head():
    axes = np.array([(x, y) for y in (-1, 0, 1) for x in (-1, 0, 1)], dtype=float)
    features = np.zeros((90, 8))
    features[:, :2] = np.repeat(axes, 10, axis=0)
    targets = np.repeat(axes * [730, 410] + [960, 540], 10, axis=0)
    profile = CalibrationProfile.fit(features, targets, 0, 1920, 1080)
    predicted = np.array([profile.predict(row) for row in features[::10]])
    assert np.max(np.linalg.norm(predicted - targets[::10], axis=1)) < 5


@pytest.mark.parametrize("axis", [0, 1])
def test_initial_calibration_rejects_samples_that_only_distinguish_one_axis(axis):
    axes = np.array([(x, y) for y in (-1, 0, 1) for x in (-1, 0, 1)], dtype=float)
    features = np.zeros((90, 8))
    features[:, axis] = np.repeat(axes[:, axis], 10)
    targets = np.repeat(axes * [730, 410] + [960, 540], 10, axis=0)
    with pytest.raises(ValueError, match="구분되지"):
        CalibrationProfile.fit(features, targets, 0, 1920, 1080)


@pytest.mark.parametrize("noisy_eye", [0, 2])
def test_calibration_avoids_the_eye_with_inconsistent_iris_positions(noisy_eye, tmp_path):
    rng = np.random.default_rng(75)
    axes = np.array([(x, y) for y in (-0.1, 0, 0.1) for x in (-0.15, 0, 0.15)])
    signal = np.repeat(axes, 40, axis=0)
    features = np.zeros((len(signal), 8))
    features[:, :2] = signal + rng.normal(0, 0.0002, signal.shape)
    features[:, 2:4] = signal + rng.normal(0, 0.0002, signal.shape)
    features[:, noisy_eye : noisy_eye + 2] += rng.normal(0, 0.025, signal.shape)
    targets = signal * [6000, 4500] + [1280, 800]
    profile = CalibrationProfile.fit(features, targets, 0, 2560, 1600)

    heldout = rng.uniform([-0.12, -0.08], [0.12, 0.08], size=(100, 2))
    observations = np.zeros((len(heldout), 8))
    observations[:, :2] = heldout + rng.normal(0, 0.0002, heldout.shape)
    observations[:, 2:4] = heldout + rng.normal(0, 0.0002, heldout.shape)
    observations[:, noisy_eye : noisy_eye + 2] += rng.normal(0, 0.025, heldout.shape)
    errors = np.linalg.norm(
        np.array([profile.predict(row) for row in observations])
        - (heldout * [6000, 4500] + [1280, 800]),
        axis=1,
    )
    assert np.median(errors) < 10
    assert profile.eye_selection is (EyeSelection.LEFT if noisy_eye == 0 else EyeSelection.RIGHT)

    profile = CalibrationProfile.fit(features, targets + [25, -15], 0, 2560, 1600)
    path = tmp_path / "profile.json"
    profile.save(path)
    loaded = CalibrationProfile.load(path, 0, 2560, 1600)
    assert loaded == profile
    errors = np.linalg.norm(
        np.array([loaded.predict(row) for row in observations])
        - (heldout * [6000, 4500] + [1305, 785]),
        axis=1,
    )
    assert np.median(errors) < 10


def test_comparable_eyes_keep_binocular_prediction():
    features, targets = training()
    profile = CalibrationProfile.fit(features, targets, 0, 1920, 1080)
    assert profile.eye_selection is EyeSelection.BOTH
    errors = np.linalg.norm(np.array([profile.predict(row) for row in features]) - targets, axis=1)
    assert np.max(errors) < 2


def test_version_two_profile_keeps_its_predictions_without_rewriting_it(tmp_path):
    features, targets = training()
    profile = CalibrationProfile.fit(features, targets, 0, 1920, 1080)
    path = tmp_path / "profile.json"
    profile.save(path)
    data = json.loads(path.read_text())
    data["version"] = 2
    data.pop("eye_selection")
    path.write_text(json.dumps(data))
    original = path.read_bytes()
    loaded = CalibrationProfile.load(path, 0, 1920, 1080)
    assert loaded.eye_selection is EyeSelection.BOTH
    assert [loaded.predict(row) for row in features] == [profile.predict(row) for row in features]
    assert path.read_bytes() == original


def test_stored_legacy_correction_still_loads_without_a_quick_calibration_action(tmp_path):
    features, targets = training()
    profile = CalibrationProfile.fit(features, targets, 0, 1920, 1080)
    baseline = np.array([profile.predict(row) for row in features])
    profile.correction = [[25, -15], [0, 0], [0, 0]]
    path = tmp_path / "profile.json"
    profile.save(path)
    loaded = CalibrationProfile.load(path, 0, 1920, 1080)
    assert np.allclose(np.array([loaded.predict(row) for row in features]), baseline + [25, -15])


@pytest.mark.parametrize("selection", ["nose", None, 42, ["both"]])
def test_invalid_eye_selection_is_rejected_without_rewriting_profile(tmp_path, selection):
    features, targets = training()
    path = tmp_path / "profile.json"
    CalibrationProfile.fit(features, targets, 0, 1920, 1080).save(path)
    data = json.loads(path.read_text())
    data["eye_selection"] = selection
    path.write_text(json.dumps(data))
    original = path.read_bytes()
    with pytest.raises(ValueError, match="눈 선택"):
        CalibrationProfile.load(path, 0, 1920, 1080)
    assert path.read_bytes() == original


def test_version_two_profile_cannot_claim_a_different_eye_mapping(tmp_path):
    features, targets = training()
    path = tmp_path / "profile.json"
    CalibrationProfile.fit(features, targets, 0, 1920, 1080).save(path)
    data = json.loads(path.read_text())
    data.update(version=2, eye_selection="left")
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="눈 선택"):
        CalibrationProfile.load(path, 0, 1920, 1080)


def test_version_three_profile_needs_its_eye_selection(tmp_path):
    features, targets = training()
    path = tmp_path / "profile.json"
    CalibrationProfile.fit(features, targets, 0, 1920, 1080).save(path)
    data = json.loads(path.read_text())
    data["version"] = 3
    data.pop("eye_selection")
    path.write_text(json.dumps(data))
    original = path.read_bytes()
    with pytest.raises(ValueError, match="눈 선택"):
        CalibrationProfile.load(path, 0, 1920, 1080)
    assert path.read_bytes() == original


def test_eye_choice_does_not_trade_corner_bias_for_lower_average_noise():
    rng = np.random.default_rng(319)
    grid = np.array([(x, y) for y in (-0.1, 0, 0.1) for x in (-0.15, 0, 0.15)])
    fixations = np.repeat(grid, 40, axis=0)
    features = np.zeros((len(fixations), 8))
    features[:, :2] = fixations + rng.normal(0, 0.01, fixations.shape)
    features[:, 2:4] = fixations + rng.normal(0, 0.0002, fixations.shape)
    # One otherwise quiet iris is consistently misplaced during a corner fixation.
    features[:40, 2] += 0.01
    targets = fixations * [6000, 4500] + [1280, 800]
    selected = CalibrationProfile.fit(features, targets, 0, 2560, 1600)
    binocular_features = features.copy()
    average = (features[:, :2] + features[:, 2:4]) / 2
    binocular_features[:, :2] = binocular_features[:, 2:4] = average
    binocular = CalibrationProfile.fit(binocular_features, targets, 0, 2560, 1600)

    heldout = np.repeat(grid, 1000, axis=0)
    observations = np.zeros((len(heldout), 8))
    observations[:, :2] = heldout + rng.normal(0, 0.01, heldout.shape)
    observations[:, 2:4] = heldout + rng.normal(0, 0.0002, heldout.shape)
    binocular_observations = observations.copy()
    average = (observations[:, :2] + observations[:, 2:4]) / 2
    binocular_observations[:, :2] = binocular_observations[:, 2:4] = average
    worst_bias = []
    for profile, values in ((selected, observations), (binocular, binocular_observations)):
        estimates = np.array([profile.predict(row) for row in values]).reshape(9, 1000, 2)
        offsets = np.median(estimates, axis=1) - (grid * [6000, 4500] + [1280, 800])
        worst_bias.append(float(np.max(np.linalg.norm(offsets, axis=1))))
    assert worst_bias[0] <= worst_bias[1] + 2
