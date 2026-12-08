from pathlib import Path
from types import SimpleNamespace

import pytest

from gaze_mouse import camera_worker
from gaze_mouse.camera_protocol import ERRORS
from gaze_mouse.camera_worker import CameraWorker, PreparedCameraIsolation, worker_command
from gaze_mouse.windows_isolation import AppContainerPolicy, IsolationError


@pytest.fixture
def prepared(tmp_path):
    runtime, temporary = tmp_path / "runtime", tmp_path / "profile-temp"
    runtime.mkdir()
    temporary.mkdir()
    executable = runtime / "GazeMouse-CameraWorker.exe"
    executable.write_bytes(b"test fixture, never executed")
    model = runtime / "_internal/models/face_landmarker.task"
    model.parent.mkdir(parents=True)
    model.write_bytes(b"test fixture, never inferred")
    return PreparedCameraIsolation(runtime, temporary, AppContainerPolicy("S-1-15-2-123")), model


def test_prepared_command_uses_only_copied_worker_and_model(prepared):
    isolation, model = prepared
    assert worker_command(2, model, isolation=isolation) == [
        str(isolation.runtime / "GazeMouse-CameraWorker.exe"),
        "--camera",
        "2",
        "--model",
        str(model),
        "--profile-sid",
        isolation.policy.sid,
        "--isolation-device",
        "none",
    ]
    assert worker_command(2, model, isolation=isolation, synthetic=True)[-1] == "--synthetic"


@pytest.mark.parametrize(
    "damage", ["missing_worker", "missing_model", "external_model", "bad_camera"]
)
def test_invalid_preparation_never_constructs_worker(prepared, damage):
    isolation, model = prepared
    camera = 0
    if damage == "missing_worker":
        (isolation.runtime / "GazeMouse-CameraWorker.exe").unlink()
    elif damage == "missing_model":
        model.unlink()
    elif damage == "external_model":
        model = isolation.temporary / "face_landmarker.task"
    else:
        camera = 11
    with pytest.raises(ValueError):
        CameraWorker(camera, model, isolation=isolation)


def test_prepared_directories_must_exist_and_be_absolute(prepared):
    isolation, _ = prepared
    with pytest.raises(ValueError):
        PreparedCameraIsolation(Path("relative"), isolation.temporary, isolation.policy)
    with pytest.raises(ValueError):
        PreparedCameraIsolation(
            isolation.runtime, isolation.temporary / "missing", isolation.policy
        )


def test_runtime_replaced_by_link_is_rejected_again_before_command_creation(prepared, monkeypatch):
    isolation, model = prepared
    original = Path.is_junction
    monkeypatch.setattr(
        Path, "is_junction", lambda path: path == isolation.runtime or original(path)
    )
    with pytest.raises(ValueError, match="linked_isolated_camera_runtime"):
        CameraWorker(0, model, isolation=isolation)


def test_isolated_launch_receives_clean_environment_and_profile_temp(prepared, monkeypatch):
    isolation, model = prepared
    calls = []
    monkeypatch.setenv("JEV_API_KEY", "must-not-be-inherited")
    monkeypatch.setenv("HTTP_PROXY", "must-not-be-inherited")

    def launch(command, environment, *, isolation):
        calls.append((command, environment, isolation))
        return SimpleNamespace()

    monkeypatch.setattr(camera_worker, "WindowsCameraProcess", launch)
    monkeypatch.setattr(
        camera_worker.threading, "Thread", lambda **kwargs: SimpleNamespace(start=lambda: None)
    )
    worker = CameraWorker(0, model, isolation=isolation)
    worker.start()
    command, environment, policy = calls[0]
    assert command == worker_command(0, model, isolation=isolation)
    assert policy == isolation.policy
    assert environment["TEMP"] == environment["TMP"] == str(isolation.temporary)
    assert "must-not-be-inherited" not in environment.values()
    assert worker.failure is None


@pytest.mark.parametrize("fault", [IsolationError("bad_token"), OSError("bad_setup")])
def test_isolated_launch_failure_never_retries_unguarded(prepared, monkeypatch, fault):
    isolation, model = prepared
    calls = []

    def launch(*args, **kwargs):
        assert kwargs["isolation"] == isolation.policy
        calls.append("isolated")
        raise fault

    monkeypatch.setattr(camera_worker, "WindowsCameraProcess", launch)
    monkeypatch.setattr(
        camera_worker.subprocess, "Popen", lambda *a, **k: pytest.fail("No fallback")
    )
    worker = CameraWorker(0, model, isolation=isolation)
    worker.start()
    assert worker.poll() == ("error", ERRORS["isolation_failed"])
    assert calls == ["isolated"] and worker.process is None
    worker.close()


def test_isolation_on_nonwindows_never_falls_back_to_popen(prepared, monkeypatch):
    isolation, model = prepared
    monkeypatch.setattr(camera_worker.sys, "platform", "linux")
    monkeypatch.setattr(
        camera_worker.subprocess, "Popen", lambda *a, **k: pytest.fail("No fallback")
    )
    worker = CameraWorker(0, model, isolation=isolation)
    worker.start()
    assert worker.poll() == ("error", ERRORS["isolation_failed"])
    worker.close()
