"""Synthetic contracts only: no evidence of a real user's gaze accuracy."""

import hashlib
import json
from copy import deepcopy
from dataclasses import asdict, replace
from types import SimpleNamespace

import numpy as np
import pytest

from gaze_mouse import app
from gaze_mouse.calibration import CalibrationProfile
from gaze_mouse.camera_preview import decode_camera_message
from gaze_mouse.camera_protocol import decode_message, encode_message
from gaze_mouse.core import FrameObservation
from gaze_mouse.package_validation import REQUIRED, inspect_package
from gaze_mouse.personal_training import ModelFamily, PersonalTrainingSession, fit_personal_model
from gaze_mouse.tracking import extract_observation


def baseline(width=1920, height=1080):
    return CalibrationProfile(
        0,
        width,
        height,
        [0, 0],
        [1, 1],
        [[width / 2, height / 2], [3000, 0], [0, 2500], [0, 0], [0, 0], [0, 0]],
        [[0, 0], [0, 0], [0, 0]],
    )


def collected(profile=None, *, motion_bias=True):
    """Independent fixture: eye displacement from head motion, not the fitted design."""
    session = PersonalTrainingSession(profile or baseline())
    rng = np.random.default_rng(431)
    for block in session.blocks:
        yaw, pitch, roll = rng.uniform(-1, 1, (3, 30)) * np.array([[0.25], [0.18], [0.12]])
        scale = 0.18 + rng.uniform(-0.03, 0.03, 30)
        cx, cy = 0.5 + rng.uniform(-0.07, 0.07, (2, 30))
        eyes = np.tile(
            (np.array(block.target) - [session.width / 2, session.height / 2]) / [3000, 2500],
            (30, 1),
        )
        if motion_bias:
            eyes[:, 0] += 0.08 * yaw + 0.25 * (cx - 0.5) + 0.65 * (scale - 0.18) + 0.02 * roll
            eyes[:, 1] += 0.07 * pitch + 0.25 * (cy - 0.5) - 0.4 * (scale - 0.18)
        left = eyes + rng.normal(0, 0.0005, eyes.shape)
        right = eyes + rng.normal(0, 0.0005, eyes.shape)
        block.samples = [
            tuple(r) for r in np.column_stack((left, right, yaw, pitch, roll, scale, cx, cy))
        ]
        block.observed = 150
    session.index = len(session.blocks)
    return session


@pytest.fixture(scope="module")
def trained():
    session = collected()
    profile, report = session.finish()
    assert profile is not None, report
    return session, profile, report


def observation(t, *, eye=0.3, confidence=1, center=(0.5, 0.5)):
    return FrameObservation(
        t, confidence, (0.03, 0.02, 0.03, 0.02, 0, 0, 0, 0.18), eye, face_center=center
    )


@pytest.mark.parametrize(
    "axis,side,hint",
    [
        (7, "low", "가까이"),
        (7, "high", "멀리"),
        (8, "low", "위치"),
        (4, "high", "기울기"),
        (0, "high", "화면 가운데"),
    ],
)
def test_personal_model_reports_action_for_the_rejected_observation(trained, axis, side, hint):
    _, profile, _ = trained
    model = profile.personal
    row = np.array(model.mean)
    row[axis] = model.lower[axis] - 0.01 if side == "low" else model.upper[axis] + 0.01
    with pytest.raises(ValueError, match=hint):
        profile.predict(row[:8], face_center=row[8:])
    # Offline batch evaluation has no single camera position to correct.
    with pytest.raises(ValueError, match="학습할 때의 자세"):
        model.predict(np.stack([row, model.mean]))


def test_old_observations_remain_v1_and_new_face_positions_roundtrip_through_preview_decoder():
    old = observation(1, center=None)
    wire = encode_message("observation", old)
    assert json.loads(wire)["v"] == 1
    assert "face_center" not in json.loads(wire)["value"]
    assert decode_message(wire) == ("observation", old)
    new = observation(2)
    wire = encode_message("observation", new)
    assert json.loads(wire)["v"] == 2
    assert decode_camera_message(wire, allow_preview=True) == ("observation", new)


@pytest.mark.parametrize(
    "center", [None, [0.5], [0.5, 0.5, 0.5], [-0.1, 0.5], [True, 0.5], [float("nan"), 0.5]]
)
def test_v2_rejects_missing_or_invalid_face_position(center):
    body = json.loads(encode_message("observation", observation(1)))
    body["value"]["face_center"] = center
    with pytest.raises(ValueError):
        decode_message((json.dumps(body) + "\n").encode())


def test_image_translation_preserves_eye_axes_but_is_available_for_personal_training():
    points = [SimpleNamespace(x=0.5, y=0.5) for _ in range(478)]
    for i, x in ((33, 0.3), (133, 0.4), (362, 0.6), (263, 0.7), (468, 0.35), (473, 0.65)):
        points[i].x = x
    result = SimpleNamespace(face_landmarks=[points], facial_transformation_matrixes=[np.eye(4)])
    before = extract_observation(result, 1280, 720, 1)
    for point in points:
        point.x += 0.05
        point.y += 0.03
    after = extract_observation(result, 1280, 720, 2)
    assert np.allclose(before.features, after.features)
    assert np.allclose(after.face_center, [0.55, 0.53])


def test_collection_uses_ui_deadline_and_drops_blinks_delayed_and_duplicate_frames():
    session = PersonalTrainingSession(baseline())
    session.advance(10)
    for index in range(135):
        t = 10 + index / 30
        session.advance(t)
        obs = observation(t, eye=0 if 75 <= index < 85 else 0.3)
        session.feed(obs)
        session.feed(obs)
    block = session.blocks[0]
    assert 25 <= len(block.samples) <= 40
    assert block.observed == 105
    assert block.excluded >= 10
    session.advance(99)  # Long UI stall advances just one visible point.
    assert session.index == 1
    session.feed(observation(98.9))
    session.feed(observation(99.5))  # A future observation is not a clock source.
    assert session.blocks[1].samples == []
    assert session.blocks[1].observed == 0


def test_training_retries_missing_block_and_ignores_tracking_loss_during_settle():
    session = PersonalTrainingSession(baseline())
    session.advance(10)
    session.advance(15)
    assert session.index == 0 and session.retrying_block
    for frame in range(149):
        now = 15 + frame / 30
        session.advance(now)
        session.feed(observation(now, confidence=0 if frame < 30 else 1))
    block = session.blocks[0]
    assert block.usable and block.observed == 119 and block.excluded < 4
    session.advance(20)
    assert session.index == 1 and not session.retrying_block


def test_affine_blend_profile_roundtrips_and_uses_shared_runtime_equation(tmp_path):
    from gaze_mouse.personal_training import _fit

    session = collected()
    train = [block for block in session.blocks if not block.held_out]
    values = np.concatenate([block.samples for block in train])
    groups = np.repeat(np.arange(len(train)), [len(block.samples) for block in train])
    targets = np.array([block.target for block in train])[groups]
    affine = _fit(values, targets, groups, 1.0, session.dataset_id, ModelFamily.AFFINE_BLEND)
    profile = replace(session.baseline, version=5, personal=affine)
    row = values[0]
    expected = (
        0.75 * np.array(session.baseline.predict_unclipped(row[:8])) + 0.25 * affine.predict(row)[0]
    )
    path = tmp_path / "personal-model.json"
    profile.save(path)
    restored = CalibrationProfile.load(path, 0, session.width, session.height)
    assert np.allclose(restored.predict_unclipped(row[:8], face_center=row[8:]), expected)


def test_partial_collection_is_explicit_local_data_and_exclusive(tmp_path):
    session = PersonalTrainingSession(baseline())
    session.blocks[0].samples = [tuple(observation(1).features) + (0.5, 0.5)]
    session.aborted = True
    path = session.save(tmp_path / "personal-training")
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved == json.loads(json.dumps(session.dataset()))
    assert not saved["complete"] and saved["aborted"]
    assert not saved["video_saved"] and not saved["network_used"]
    assert set(saved["blocks"][0]) == {
        "target",
        "motion",
        "held_out",
        "samples",
        "observed",
        "excluded",
    }
    with pytest.raises(ValueError):
        session.save(tmp_path / "personal-training")
    with pytest.raises(ValueError, match="끝나지"):
        session.finish()


def test_personal_fit_reduces_synthetic_motion_error_on_unseen_points_and_roundtrips(
    trained, tmp_path
):
    session, profile, report = trained
    assert report["eligible"] and not report["release_pass"]
    assert report["before"]["median_block_error_px"] > 30
    assert report["after"]["median_block_error_px"] < 5
    assert {b.target for b in session.blocks if b.held_out}.isdisjoint(
        {b.target for b in session.blocks if not b.held_out}
    )
    path = tmp_path / "profile.json"
    profile.save(path)
    loaded = CalibrationProfile.load(path, 0, 1920, 1080)
    assert loaded == profile
    for row in session.blocks[-1].samples:
        assert loaded.predict(row[:8], face_center=row[8:]) == profile.predict(
            row[:8], face_center=row[8:]
        )


def test_validation_labels_never_train_or_tune_the_candidate(trained):
    session, profile, _ = trained
    changed = deepcopy(session.blocks)
    for block in changed:
        if block.held_out:
            block.target = (block.target[0] + 150, block.target[1] + 150)
    candidate, report = fit_personal_model(changed, session.baseline, session.dataset_id)
    assert report["alpha"] == profile.personal.alpha
    assert candidate is None
    # Identical training coefficients even when all holdout labels change.
    import gaze_mouse.personal_training as training

    original_fit = training._fit
    fitted = []
    with pytest.MonkeyPatch.context() as patch:

        def record(*args):
            result = original_fit(*args)
            fitted.append(result)
            return result

        patch.setattr(training, "_fit", record)
        fit_personal_model(changed, session.baseline, session.dataset_id)
    assert fitted[-1] == profile.personal


@pytest.mark.parametrize("stationary", ["all", "roll"])
def test_static_head_and_bad_tracking_are_not_accepted_as_motion_training(stationary):
    session = collected()
    for block in session.blocks:
        block.samples = [
            (*row[:4], 0, 0, 0, 0.18, 0.5, 0.5) if stationary == "all" else (*row[:6], 0, *row[7:])
            for row in block.samples
        ]
    with pytest.raises(ValueError, match="변화 표본"):
        session.finish()
    session.blocks[0].excluded = 100
    with pytest.raises(ValueError, match="유효 표본"):
        session.finish()


def test_good_baseline_does_not_get_replaced_by_an_unnecessary_model():
    profile, report = collected(motion_bias=False).finish()
    assert profile is None and not report["eligible"]


def test_personal_model_requires_pose_and_rejects_out_of_training_range(trained):
    session, profile, _ = trained
    row = session.blocks[-1].samples[0]
    with pytest.raises(ValueError, match="얼굴 위치"):
        profile.predict(row[:8])
    with pytest.raises(ValueError, match="자세 범위"):
        profile.predict(row[:8], face_center=(0.99, 0.99))


def install_baseline(window, monkeypatch):
    window.timer.stop()
    clock = [10.0]
    monkeypatch.setattr(app, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    window.input.clock = lambda: clock[0]
    profile = baseline(window.width_px, window.height_px)
    window.profile = profile
    profile.save(window.profile_path)
    window.session_calibrated = True
    window.latest = observation(10)
    return clock, profile


def test_consent_decline_does_not_collect_and_pauses_before_dialog(window, monkeypatch):
    _, profile = install_baseline(window, monkeypatch)
    window.input.arm(True)

    def decline(*args):
        assert not window.input.active
        assert window.training_dialog_open
        window.toggle_control()
        assert not window.input.active
        return app.QMessageBox.StandardButton.No

    monkeypatch.setattr(app.QMessageBox, "question", decline)
    window.begin_training()
    assert window.training is None and window.profile is profile
    assert not (window.directory / "personal-training").exists()


def test_camera_change_during_consent_prevents_collection(window, monkeypatch):
    install_baseline(window, monkeypatch)

    def accept(*args):
        window.latest = None
        return app.QMessageBox.StandardButton.Yes

    monkeypatch.setattr(app.QMessageBox, "question", accept)
    window.begin_training()
    assert window.training is None and "바뀌었습니다" in window.message


def test_collection_cancels_without_click_and_keeps_partial_data_and_profile(window, monkeypatch):
    clock, profile = install_baseline(window, monkeypatch)
    original = window.profile_path.read_bytes()
    monkeypatch.setattr(
        app.QMessageBox, "question", lambda *args: app.QMessageBox.StandardButton.Yes
    )
    window.begin_training()
    assert window.overlay.training is window.training
    assert not window.input.active
    for index in range(1, 50):
        clock[0] = 10 + index / 30
        window.on_observation(observation(clock[0]))
    window.input.hotkey = "paused"
    window.tick()
    assert window.training is None and window.overlay.training is None
    assert not window.f9_resume and not window.input.active and not window.input.backend.events
    assert window.profile is profile and window.profile_path.read_bytes() == original
    reports = list((window.directory / "personal-training").glob("personal-training-*.json"))
    assert len(reports) == 1 and json.loads(reports[0].read_text())["aborted"]


def test_apply_reuses_personal_model_next_session_but_never_starts_input(window, monkeypatch):
    _, profile = install_baseline(window, monkeypatch)
    window.calibration_notice = "이전 보정 실패"
    window.anchor = (100, 200)
    session = collected(profile)
    monkeypatch.setattr(
        app.QMessageBox, "question", lambda *args: app.QMessageBox.StandardButton.Yes
    )
    window.training = window.overlay.training = session
    window.finish_training()
    assert window.profile.personal is not None, window.message
    assert window.session_calibrated and not window.input.active
    assert window.calibration_notice is None and window.anchor is None
    saved = asdict(window.profile)
    window.profile = None
    window.load_profile()
    assert asdict(window.profile) == saved
    assert window.session_calibrated and not window.input.active and not window.input.backend.events
    assert (window.directory / "calibration-before-personal.json").exists()


def test_old_worker_does_not_begin_training_or_silently_use_personal_model(
    window, monkeypatch, trained
):
    install_baseline(window, monkeypatch)
    window.latest = observation(10, center=None)
    window.begin_training()
    assert window.training is None and "업데이트" in window.message
    _, profile, _ = trained
    window.profile = replace(profile, width=window.width_px, height=window.height_px)
    window.latest = None
    window.input.arm(True)
    window.on_observation(observation(10, center=None))
    assert not window.input.active and not window.input.backend.events
    assert window.overlay.point is None and "얼굴 위치" in window.message


def test_partial_sample_delete_preserves_model_and_unrelated_files(window, monkeypatch):
    install_baseline(window, monkeypatch)
    session = collected()
    sample = session.save(window.directory / "personal-training")
    unrelated = sample.parent / "notes.json"
    unrelated.write_text("keep", encoding="utf-8")
    original = window.profile_path.read_bytes()
    monkeypatch.setattr(
        app.QMessageBox, "question", lambda *args: app.QMessageBox.StandardButton.Yes
    )
    window.delete_training_samples()
    assert not sample.exists() and unrelated.read_text() == "keep"
    assert window.profile_path.read_bytes() == original


def test_normal_calibration_still_serializes_for_old_app(tmp_path):
    profile = baseline()
    path = tmp_path / "profile.json"
    profile.save(path)
    payload = json.loads(path.read_text())
    assert "personal" not in payload
    assert CalibrationProfile.load(path, 0, 1920, 1080) == profile


@pytest.mark.parametrize("damage", ["coefficient", "scale", "bounds", "version", "identifier"])
def test_corrupt_personal_model_never_loads(trained, tmp_path, damage):
    _, profile, _ = trained
    payload = asdict(profile)
    model = payload["personal"]
    if damage == "coefficient":
        model["coefficients"][0][0] = float("nan")
    elif damage == "scale":
        model["scale"][0] = 0
    elif damage == "bounds":
        model["lower"][0] = model["upper"][0] + 1
    elif damage == "version":
        payload["version"] = 4
    else:
        model["dataset_id"] = "invalid"
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError):
        CalibrationProfile.load(path, 0, 1920, 1080)


def test_storage_is_bounded_and_existing_samples_are_not_pruned(tmp_path):
    paths = []
    for _ in range(5):
        paths.append(PersonalTrainingSession(baseline()).save(tmp_path))
    before = [p.read_bytes() for p in paths]
    with pytest.raises(ValueError, match="5개"):
        PersonalTrainingSession(baseline()).save(tmp_path)
    assert [p.read_bytes() for p in paths] == before


@pytest.mark.parametrize(
    "filename",
    [
        "personal-training/any.json",
        "Personal-Model.json",
        "personal-training-backup.json",
    ],
)
def test_package_rejects_private_personal_training_content(tmp_path, filename):
    for name in REQUIRED:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"synthetic")
    private = tmp_path / filename
    private.parent.mkdir(parents=True, exist_ok=True)
    private.write_text("private fixture", encoding="utf-8")
    with pytest.raises(ValueError, match="Private content"):
        inspect_package(tmp_path, expected_model_hash=hashlib.sha256(b"synthetic").hexdigest())


def test_sample_save_failure_keeps_previous_profile_and_input_paused(window, monkeypatch):
    install_baseline(window, monkeypatch)
    session = collected(window.profile)
    saved = window.profile_path.read_bytes()

    def fail_save(*args):
        raise OSError("synthetic disk full")

    monkeypatch.setattr(session, "save", fail_save)
    window.training = window.overlay.training = session
    window.finish_training()
    assert "저장" not in window.message or "실패" in window.message
    assert window.profile_path.read_bytes() == saved
    assert not window.input.active and window.training is None


def test_declining_improved_model_preserves_baseline(window, monkeypatch):
    install_baseline(window, monkeypatch)
    saved = window.profile_path.read_bytes()
    window.training = window.overlay.training = collected(window.profile)
    monkeypatch.setattr(
        app.QMessageBox, "question", lambda *args: app.QMessageBox.StandardButton.No
    )
    window.finish_training()
    assert window.profile_path.read_bytes() == saved
    assert not (window.directory / "personal-model.json").exists()
    assert not window.input.active and not window.input.backend.events


def test_personal_accuracy_reports_out_of_range_instead_of_hiding_missing_predictions(trained):
    from gaze_mouse.accuracy import AccuracySession

    _, profile, _ = trained
    session = AccuracySession(1920, 1080, 0, profile)
    session.advance(10)
    for frame in range(80):
        session.feed(observation(10 + frame / 30, center=(0.99, 0.99)))
    report = session.report()
    assert report["tracking"]["model_rejections"] == 80
    assert report["tracking"]["accepted_accuracy_samples"] == 0
    assert not report["measurement_valid"]


def test_saved_samples_retrain_identically_without_new_capture(trained, tmp_path):
    session, profile, report = trained
    path = session.save(tmp_path)
    original = path.read_bytes()
    loaded = PersonalTrainingSession.load(path, camera=0, width=1920, height=1080)
    assert loaded.dataset() == session.dataset()
    assert loaded.finish() == (profile, report)
    assert path.read_bytes() == original


@pytest.mark.parametrize(
    "damage", ["image", "phase", "label", "incomplete", "count", "nonfinite", "feature", "camera"]
)
def test_malformed_training_files_are_rejected(tmp_path, damage):
    data = collected().dataset()
    block = data["blocks"][0]
    if damage == "image":
        block["image"] = "private data cannot be accepted"
    elif damage == "phase":
        block["held_out"] = True
    elif damage == "label":
        block["target"] = [999, 999]
    elif damage == "incomplete":
        data["complete"] = False
    elif damage == "count":
        block["samples"] *= 100
    elif damage == "nonfinite":
        block["samples"][0] = [float("nan")] * 10
    elif damage == "feature":
        data["feature_schema"] = "another coordinate convention"
    else:
        data["camera"] = False
    path = tmp_path / "personal-training-invalid.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError):
        PersonalTrainingSession.load(path, camera=0, width=1920, height=1080)


def test_ui_can_retrain_saved_samples_without_camera_or_duplicate_raw_data(window, monkeypatch):
    install_baseline(window, monkeypatch)
    path = collected(window.profile).save(window.directory / "personal-training")
    original = path.read_bytes()
    window.latest = None
    monkeypatch.setattr(app.QFileDialog, "getOpenFileName", lambda *args: (str(path), ""))
    monkeypatch.setattr(
        app.QMessageBox, "question", lambda *args: app.QMessageBox.StandardButton.Yes
    )
    window.train_saved_samples()
    assert window.profile.personal is not None, window.message
    assert path.read_bytes() == original
    assert len(list(path.parent.glob("personal-training-*.json"))) == 1
    assert window.camera is None and not window.input.active and not window.input.backend.events


def test_resume_reuses_valid_blocks_and_preserves_interrupted_file(window, monkeypatch):
    clock, profile = install_baseline(window, monkeypatch)
    session = collected(profile)
    for block in session.blocks[4:]:
        block.samples.clear()
        block.observed = 0
    session.blocks[1].excluded = 100
    session.blocks[3].samples = session.blocks[3].samples[:10]
    session.aborted = True
    path = session.save(window.directory / "personal-training")
    original = path.read_bytes()
    window.session_calibrated = False  # Reopening loads the saved ordinary calibration.
    monkeypatch.setattr(app.QFileDialog, "getOpenFileName", lambda *args: (str(path), ""))

    def accept(*args):
        assert window.training_dialog_open and not window.input.active
        assert "기존 2구간" in args[2]
        return app.QMessageBox.StandardButton.Yes

    monkeypatch.setattr(app.QMessageBox, "question", accept)
    window.resume_training()
    resumed = window.training
    assert resumed is not None, window.message
    assert resumed.index == 1 and resumed.blocks[1].observed == 0
    assert resumed.blocks[0] == session.blocks[0]
    assert resumed.blocks[2] == session.blocks[2]
    for frame in range(149):
        clock[0] = 10 + frame / 30
        resumed.advance(clock[0])
        resumed.feed(observation(clock[0]))
    resumed.advance(15)
    assert resumed.index == 3 and resumed.blocks[3].samples == []
    assert not window.session_calibrated and not window.input.backend.events
    window.cancel_training()
    assert path.read_bytes() == original
    assert len(list(path.parent.glob("personal-training-*.json"))) == 2
    with pytest.raises(ValueError, match="현재 보정과 다릅니다"):
        PersonalTrainingSession.resume(path, baseline=replace(profile, eye_threshold=0.2))


def test_tracking_loss_discards_previous_fixation_and_filter_history(window, monkeypatch):
    clock, _ = install_baseline(window, monkeypatch)
    window.latest = None
    window.on_observation(observation(clock[0]))
    assert window.gaze is not None
    clock[0] += 0.04
    window.on_observation(observation(clock[0], confidence=0))
    assert window.gaze is window.gaze_timestamp is window.overlay.point is None
    assert all(axis.t is None for axis in window.filters)


@pytest.mark.parametrize("index", [0, 25, 50, 81])
def test_training_and_validation_overlay_render_without_calibration_kind(window, index):
    session = PersonalTrainingSession(baseline(window.width_px, window.height_px))
    session.index = index
    session.progress = 0.4
    window.overlay.training = session
    try:
        assert not window.overlay.grab().isNull()
    finally:
        window.overlay.training = None
    assert not window.input.active and not window.input.backend.events
