import json

import numpy as np
import pytest

from gaze_mouse.calibration import CalibrationProfile, EyeSelection


def samples(*, columns=5, rows=5, nonlinear=False, noise=0.0002, seed=11):
    rng = np.random.default_rng(seed)
    grid = np.array(
        [(x, y) for y in np.linspace(-0.8, 0.8, rows) for x in np.linspace(-0.8, 0.8, columns)]
    )

    def observe(positions):
        x, y = positions[:, 0], positions[:, 1]
        axes = (
            np.column_stack(
                (
                    0.1 * (x + 0.18 * x**3 + 0.08 * x * y**2),
                    0.06 * (y + 0.20 * y**3 + 0.1 * y * x**2),
                )
            )
            if nonlinear
            else positions * [0.1, 0.06]
        )
        axes += rng.normal(0, noise, axes.shape)
        return np.column_stack((axes, axes, np.zeros((len(axes), 3)), np.full(len(axes), 0.2)))

    training = np.repeat(grid, 40, axis=0)
    heldout = rng.uniform(-0.95, 0.95, (500, 2))
    return (
        observe(training),
        training * [960, 540] + [960, 540],
        observe(heldout),
        heldout * [960, 540] + [960, 540],
    )


@pytest.mark.parametrize("seed", [11, 47, 91])
def test_precision_can_model_nonquadratic_mapping_on_independent_positions(seed, tmp_path):
    features, labels, observed, expected = samples(nonlinear=True, seed=seed)
    profile = CalibrationProfile.fit(features, labels, 0, 1920, 1080)
    assert profile.degree == 3 and profile.eye_selection is EyeSelection.BOTH
    errors = np.linalg.norm(np.array([profile.predict(row) for row in observed]) - expected, axis=1)
    assert np.median(errors) < 10 and np.quantile(errors, 0.95) < 15
    assert 0 <= profile.validation_median_px <= profile.validation_max_px < 15
    path = tmp_path / "profile.json"
    profile.save(path)
    loaded = CalibrationProfile.load(path, 0, 1920, 1080)
    assert loaded == profile
    assert [loaded.predict(row) for row in observed] == [profile.predict(row) for row in observed]


@pytest.mark.parametrize("noise", [0.0002, 0.006])
def test_extra_targets_do_not_force_a_more_complex_model_for_affine_or_noisy_data(noise):
    features, labels, _, _ = samples(noise=noise)
    profile = CalibrationProfile.fit(features, labels, 0, 1920, 1080)
    assert profile.degree == 2


def test_cubic_is_rejected_when_average_improves_but_worst_target_worsens():
    features, labels, _, _ = samples(nonlinear=True, noise=0.001, seed=26)
    rng = np.random.default_rng(326)
    for index in rng.choice(25, 2, replace=False):
        shift = rng.normal(0, 0.008, 2)
        features[index * 40 : (index + 1) * 40, :2] += shift
        features[index * 40 : (index + 1) * 40, 2:4] += shift
    # This fixture improves the cubic score, but worsens its worst held-out target by 8px.
    profile = CalibrationProfile.fit(features, labels, 0, 1920, 1080)
    assert profile.degree == 2 and profile.validation_max_px < 115


@pytest.mark.parametrize(("columns", "rows"), [(3, 3), (6, 3), (10, 3)])
def test_sparse_vertical_coverage_keeps_the_existing_model(columns, rows):
    features, labels, observed, expected = samples(columns=columns, rows=rows)
    profile = CalibrationProfile.fit(features, labels, 0, 1920, 1080)
    assert profile.degree == 2
    errors = np.linalg.norm(np.array([profile.predict(row) for row in observed]) - expected, axis=1)
    assert np.median(errors) < 5


@pytest.mark.parametrize("version", [2, 3])
def test_legacy_models_keep_predictions_and_correction_without_rewrite(version, tmp_path):
    features, labels, observed, _ = samples(columns=3, rows=3)
    profile = CalibrationProfile.fit(features, labels, 0, 1920, 1080)
    profile.correction = [[25, -15], [0, 0], [0, 0]]
    path = tmp_path / "profile.json"
    profile.save(path)
    data = json.loads(path.read_text())
    data["version"] = version
    for field in ("degree", "validation_median_px", "validation_max_px"):
        data.pop(field)
    if version == 2:
        data.pop("eye_selection")
    path.write_text(json.dumps(data))
    original = path.read_bytes()
    loaded = CalibrationProfile.load(path, 0, 1920, 1080)
    assert [loaded.predict(row) for row in observed] == [profile.predict(row) for row in observed]
    assert path.read_bytes() == original
    assert (loaded.validation_median_px, loaded.validation_max_px) == (None, None)


@pytest.mark.parametrize(
    "change",
    [
        {"degree": True},
        {"degree": 4},
        {"degree": 3},
        {"validation_median_px": -1},
        {"validation_max_px": float("nan")},
        {"validation_median_px": 10, "validation_max_px": 2},
        {"validation_median_px": None, "validation_max_px": 2},
        {"validation_median_px": True},
    ],
)
def test_invalid_model_shape_or_quality_is_rejected_without_rewrite(change, tmp_path):
    features, labels, _, _ = samples(columns=3, rows=3)
    path = tmp_path / "profile.json"
    CalibrationProfile.fit(features, labels, 0, 1920, 1080).save(path)
    data = json.loads(path.read_text())
    data.update(change)
    path.write_text(json.dumps(data))
    original = path.read_bytes()
    with pytest.raises(ValueError):
        CalibrationProfile.load(path, 0, 1920, 1080)
    assert path.read_bytes() == original


def test_new_format_does_not_guess_a_missing_degree(tmp_path):
    features, labels, _, _ = samples(columns=3, rows=3)
    path = tmp_path / "profile.json"
    CalibrationProfile.fit(features, labels, 0, 1920, 1080).save(path)
    data = json.loads(path.read_text())
    data.pop("degree")
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="차수 정보"):
        CalibrationProfile.load(path, 0, 1920, 1080)


@pytest.mark.parametrize("version", [2, 3])
def test_legacy_format_cannot_claim_a_cubic_mapping(version, tmp_path):
    features, labels, _, _ = samples(nonlinear=True)
    path = tmp_path / "profile.json"
    CalibrationProfile.fit(features, labels, 0, 1920, 1080).save(path)
    data = json.loads(path.read_text())
    data["version"] = version
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="모델 차수"):
        CalibrationProfile.load(path, 0, 1920, 1080)


def test_extra_frames_at_one_target_cannot_change_calibrated_mapping():
    features, labels, observed, _ = samples(columns=3, rows=3, noise=0.002, seed=37)
    baseline = CalibrationProfile.fit(features, labels, 0, 1920, 1080)
    duplicate_features = np.concatenate((features, np.tile(features[:40], (9, 1))))
    duplicate_labels = np.concatenate((labels, np.tile(labels[:40], (9, 1))))
    repeated = CalibrationProfile.fit(duplicate_features, duplicate_labels, 0, 1920, 1080)
    assert repeated == baseline
    assert [repeated.predict(row) for row in observed] == [
        baseline.predict(row) for row in observed
    ]
