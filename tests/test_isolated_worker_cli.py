import importlib.util
import json
from contextlib import contextmanager
from pathlib import Path

import pytest

from gaze_mouse import isolation_workspace
from gaze_mouse.isolation_state import STATE_FILE, CleanupPhase, read_state


def load_script(monkeypatch):
    monkeypatch.setattr("gaze_mouse.tracking.CAMERA_PRIVACY_BLOCK", "explicit-test-block")
    scripts = Path(__file__).resolve().parents[1] / "scripts"
    monkeypatch.syspath_prepend(str(scripts))
    spec = importlib.util.spec_from_file_location(
        "check_isolated_worker", scripts / "check_isolated_worker.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    "fault",
    [
        None,
        "profile_create",
        "environment",
        "grant",
        "worker",
        "remove",
        "profile_remove",
        "journal_complete",
        "inspection",
        "incomplete",
    ],
)
@pytest.mark.parametrize("parent_mode", ["source", "packaged"])
def test_trial_uses_product_path_and_cleans_only_its_new_copy(
    monkeypatch, tmp_path, fault, parent_mode
):
    module = load_script(monkeypatch)
    package = tmp_path / "dist/GazeMouse"
    source = package / "GazeMouse-CameraWorker"
    source.mkdir(parents=True)
    (source / "GazeMouse-CameraWorker.exe").write_bytes(b"fixture only")
    model = package / "_internal/models/face_landmarker.task"
    model.parent.mkdir(parents=True)
    model.write_bytes(b"fixture only")
    temporary = tmp_path / "profile-temp"
    temporary.mkdir()
    monkeypatch.setattr(isolation_workspace, "inspect_package", lambda path: None)
    events = []
    original_mark = isolation_workspace.CleanupJournal.mark

    def mark(journal, phase, **kwargs):
        if fault == "journal_complete" and phase is CleanupPhase.COMPLETE:
            raise OSError("journal_write_failed")
        return original_mark(journal, phase, **kwargs)

    monkeypatch.setattr(isolation_workspace.CleanupJournal, "mark", mark)

    def phase():
        directory = next((tmp_path / "work").iterdir())
        return read_state(directory / STATE_FILE)["phase"]

    class Api:
        profile_created = profile_removed = False
        retained_for_review = False

        @contextmanager
        def profile(self, name):
            assert phase() == CleanupPhase.PROFILE_CREATING
            if fault == "profile_create":
                raise OSError("creation_failed")
            self.profile_created = True
            try:
                yield None
            finally:
                if not self.retained_for_review:
                    events.append("profile_removed")
                    if fault == "profile_remove":
                        raise OSError("remove_failed")
                    self.profile_removed = True

        def retain_for_review(self):
            assert self.profile_created and not self.profile_removed
            self.retained_for_review = True
            events.append("profile_retained")

        def sid_text(self, sid):
            return "S-1-15-2-123"

    def acl(arguments, **kwargs):
        target = Path(arguments[1])
        assert target.parent == tmp_path / "work"
        assert target.name.startswith("isolation-probe-")
        assert kwargs["check"] and kwargs["timeout"] == 10
        if arguments[2] == "/grant:r":
            assert phase() == CleanupPhase.ACL_GRANTING
            events.append("grant")
            if fault == "grant":
                raise OSError("grant_failed")
        else:
            assert arguments[2:] == ["/remove:g", "*S-1-15-2-123"]
            events.append("acl_removed")
            if fault == "remove":
                raise OSError("remove_failed")

    def check(model, *, timeout, isolation):
        assert phase() == CleanupPhase.ACTIVE
        assert timeout == 20
        assert model.is_relative_to(isolation.runtime)
        assert isolation.runtime.parent.parent == tmp_path / "work"
        assert isolation.temporary == temporary
        assert isolation.policy.sid == "S-1-15-2-123"
        events.append("worker")
        if fault == "worker":
            raise RuntimeError("worker_failed")
        return {
            "worker_guard_available": True,
            "appcontainer_token_verified": True,
            "privacy_block_observed": True,
            "worker_stopped": True,
            "pipes_closed": True,
        }

    monkeypatch.setattr(isolation_workspace, "WindowsProfile", Api)

    class Inspector:
        def __init__(self, packages):
            pass

        def inspect(self, directory, profile_name, sid):
            assert directory.parent == tmp_path / "work"
            if fault == "profile_create":
                assert sid is None and not events
                return {"status": "no_residue_observed"}
            assert sid == "S-1-15-2-123"
            assert events[-2:] == [
                "acl_removed",
                "profile_retained" if fault == "remove" else "profile_removed",
            ]
            if fault == "inspection":
                raise OSError("read_denied")
            if fault == "incomplete":
                return {"status": "incomplete"}
            return {
                "status": "residue_observed"
                if fault in ("remove", "profile_remove")
                else "no_residue_observed"
            }

    monkeypatch.setattr(isolation_workspace, "WindowsResidueInspector", Inspector)
    monkeypatch.setattr(module.subprocess, "run", acl)

    def environment(*args):
        if fault == "environment":
            raise RuntimeError("missing_profile_temp")
        return temporary, {}

    monkeypatch.setattr(isolation_workspace, "profile_environment", environment)
    monkeypatch.setattr(module, "check_blocked_worker", check)

    def packaged(executable, isolation):
        assert executable == package / "GazeMouse.exe"
        return check(
            isolation.runtime / "_internal/models/face_landmarker.task",
            timeout=20,
            isolation=isolation,
        )

    monkeypatch.setattr(module, "check_packaged_parent", packaged)
    exit_code, report_path = module.run_trial(tmp_path, parent_mode=module.ParentMode(parent_mode))
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert exit_code == (0 if fault is None else 1)
    assert report["parent_mode"] == parent_mode
    assert events[-2:] == (
        []
        if fault == "profile_create"
        else ["acl_removed", "profile_retained" if fault == "remove" else "profile_removed"]
    )
    assert events.count("worker") == (
        0 if fault in {"profile_create", "grant", "environment"} else 1
    )
    assert report["camera_capture_authorized"] is report["network_privacy_verified"] is False
    assert report["mediapipe_inference_requested"] is report["network_probe_requested"] is False
    assert report["firewall_changed"] is False
    assert report["profile_removed"] is (
        fault not in {"profile_create", "profile_remove", "remove"}
    )
    assert report["test_acl_removed"] is (fault not in {"profile_create", "remove"})
    assert report.get("cleanup_deferred", False) is (fault == "remove")
    if fault == "remove":
        assert "profile_removed" not in events
    if fault in {
        "profile_create",
        "environment",
        "grant",
        "worker",
        "remove",
        "profile_remove",
        "journal_complete",
    }:
        assert (
            report["failure_stage"]
            == {
                "profile_create": "profile_creating",
                "environment": "profile_environment",
                "grant": "acl_granting",
                "worker": "blocked_worker",
                "remove": "acl_removing",
                "profile_remove": "profile_removing",
                "journal_complete": "cleanup_journal",
            }[fault]
        )
    assert (source / "GazeMouse-CameraWorker.exe").read_bytes() == b"fixture only"
    assert phase() == (
        CleanupPhase.PROFILE_CREATING
        if fault == "profile_create"
        else CleanupPhase.COMPLETE
        if fault not in ("remove", "profile_remove", "journal_complete")
        else CleanupPhase.ACTIVE
        if fault == "remove"
        else CleanupPhase.ACL_REMOVED
    )


def test_no_flag_refuses_before_trial_creation(monkeypatch):
    module = load_script(monkeypatch)
    monkeypatch.setattr(module.sys, "argv", ["check_isolated_worker.py"])
    monkeypatch.setattr(module, "run_trial", lambda *args: pytest.fail("No changes"))
    with pytest.raises(SystemExit) as error:
        module.main()
    assert error.value.code == 2


def test_removed_camera_gate_refuses_before_package_or_profile_access(monkeypatch, tmp_path):
    module = load_script(monkeypatch)
    monkeypatch.setattr("gaze_mouse.tracking.CAMERA_PRIVACY_BLOCK", "")
    monkeypatch.setattr(
        isolation_workspace, "inspect_package", lambda *args: pytest.fail("No access")
    )
    with pytest.raises(RuntimeError, match="requires_camera_privacy_block"):
        module.run_trial(tmp_path)
    assert not (tmp_path / "work").exists()


def test_bad_package_never_creates_trial_or_profile(monkeypatch, tmp_path):
    module = load_script(monkeypatch)
    with pytest.raises(FileNotFoundError):
        module.run_trial(tmp_path)
    assert not (tmp_path / "work").exists()


@pytest.mark.parametrize(
    "damage",
    [None, "extra", "integer", "authorized", "missing", "large", "invalid", "duplicate", "exit"],
)
def test_packaged_parent_accepts_only_complete_bounded_privacy_safe_report(
    monkeypatch, tmp_path, damage
):
    module = load_script(monkeypatch)
    runtime, temporary = tmp_path / "runtime", tmp_path / "temp"
    runtime.mkdir()
    temporary.mkdir()
    isolation = module.PreparedCameraIsolation(
        runtime, temporary, module.AppContainerPolicy("S-1-15-2-123")
    )
    value = {
        "check_kind": "isolated-blocked-worker-lifecycle",
        "worker_guard_available": True,
        "privacy_block_observed": True,
        "worker_stopped": True,
        "pipes_closed": True,
        "camera_capture_authorized": False,
        "network_privacy_verified": False,
        "mediapipe_inference_requested": False,
        "real_input_sent": False,
        "appcontainer_token_verified": True,
    }
    if damage == "extra":
        value["private_data"] = "must not accept"
    elif damage == "integer":
        value["appcontainer_token_verified"] = 1
    elif damage == "authorized":
        value["camera_capture_authorized"] = True
    elif damage == "missing":
        del value["worker_stopped"]
    wire = json.dumps(value).encode()
    if damage == "large":
        wire += b" " * 4097
    elif damage == "invalid":
        wire = b"not json"
    elif damage == "duplicate":
        wire = wire[:-1] + b',"worker_stopped":true}'
    calls = []

    def run(arguments, **kwargs):
        calls.append(arguments)
        assert arguments[:2] == [str(tmp_path / "GazeMouse.exe"), "--worker-guard-test"]
        assert arguments[2:8] == [
            "--isolation-sid",
            isolation.policy.sid,
            "--isolated-runtime",
            str(runtime),
            "--isolation-temp",
            str(temporary),
        ]
        assert kwargs["timeout"] == 30 and kwargs["check"]
        assert "must-not-be-inherited" not in kwargs["env"].values()
        if damage == "exit":
            raise module.subprocess.CalledProcessError(1, arguments)
        Path(arguments[-1]).write_bytes(wire)

    monkeypatch.setenv("JEV_API_KEY", "must-not-be-inherited")
    monkeypatch.setattr(module.subprocess, "run", run)
    if damage:
        with pytest.raises((ValueError, RuntimeError, module.subprocess.CalledProcessError)):
            module.check_packaged_parent(tmp_path / "GazeMouse.exe", isolation)
    else:
        assert module.check_packaged_parent(tmp_path / "GazeMouse.exe", isolation) == value
    assert len(calls) == 1
