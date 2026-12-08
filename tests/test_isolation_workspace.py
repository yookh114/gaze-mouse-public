import threading
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from gaze_mouse import camera_session as session_module
from gaze_mouse import isolation_workspace
from gaze_mouse.camera_protocol import ERRORS
from gaze_mouse.camera_session import CameraPurpose, CameraSession, CameraState
from gaze_mouse.isolation_state import STATE_FILE, CleanupPhase, read_state
from gaze_mouse.isolation_workspace import IsolationWorkspace, PreparationCancelled
from gaze_mouse.windows_profile import WindowsProfile


def test_missing_package_never_creates_work_or_profile(tmp_path, monkeypatch):
    monkeypatch.setattr(
        isolation_workspace, "WindowsProfile", lambda: pytest.fail("No profile creation")
    )
    work = tmp_path / "work"
    session = IsolationWorkspace(tmp_path / "missing", work)
    with pytest.raises(FileNotFoundError):
        with session.prepared():
            pytest.fail("No prepared runtime")
    assert not work.exists() and session.directory is None
    with pytest.raises(RuntimeError, match="already_used"):
        with session.prepared():
            pytest.fail("No retry/reuse")


@pytest.mark.parametrize("relative", [True, False])
def test_untrusted_work_location_rejected_before_copy_or_profile(tmp_path, monkeypatch, relative):
    monkeypatch.setattr(isolation_workspace, "inspect_package", lambda path: None)
    monkeypatch.setattr(
        isolation_workspace, "WindowsProfile", lambda: pytest.fail("No profile creation")
    )
    package = tmp_path / "package"
    package.mkdir()
    work = Path("relative-work") if relative else tmp_path / "work"
    if not relative:
        original = Path.is_junction
        monkeypatch.setattr(Path, "is_junction", lambda path: path == work or original(path))
    with pytest.raises(ValueError, match="invalid_isolation_work_directory"):
        with IsolationWorkspace(package, work).prepared():
            pytest.fail("No prepared runtime")
    assert not (tmp_path / "work").exists()


@pytest.mark.parametrize("change", ["link", "identity", "parent"])
def test_acl_never_mutates_changed_staging_directory(tmp_path, monkeypatch, change):
    directory = tmp_path / "work/isolation-probe-owned"
    directory.mkdir(parents=True)
    session = IsolationWorkspace(tmp_path / "package", directory.parent)
    session.directory = directory
    session._directory_identity = (directory.stat().st_dev, directory.stat().st_ino)
    if change == "link":
        original = Path.is_symlink
        monkeypatch.setattr(Path, "is_symlink", lambda path: path == directory or original(path))
    elif change == "identity":
        session._directory_identity = (-1, -1)
    else:
        session.work = tmp_path / "other"
    monkeypatch.setattr(
        isolation_workspace.subprocess,
        "run",
        lambda *args, **kwargs: pytest.fail("No ACL mutation"),
    )
    with pytest.raises(RuntimeError, match="directory_changed"):
        session._acl("/remove:g", "*S-1-15-2-123")


def test_cancelled_prepare_never_reads_package_or_creates_work(tmp_path, monkeypatch):
    cancelled = threading.Event()
    cancelled.set()
    monkeypatch.setattr(
        isolation_workspace, "inspect_package", lambda *args: pytest.fail("No access")
    )
    session = IsolationWorkspace(tmp_path / "package", tmp_path / "work")
    with pytest.raises(PreparationCancelled):
        with session.prepared(cancellation=cancelled):
            pytest.fail("No runtime")
    assert not (tmp_path / "work").exists() and session.directory is None


@pytest.mark.parametrize("link_method", ["is_symlink", "is_junction"])
def test_linked_package_ancestor_never_creates_work_or_profile(tmp_path, monkeypatch, link_method):
    package = tmp_path / "linked-parent/package"
    package.mkdir(parents=True)
    original = getattr(Path, link_method)
    monkeypatch.setattr(Path, link_method, lambda path: path == package.parent or original(path))
    monkeypatch.setattr(
        isolation_workspace, "WindowsProfile", lambda: pytest.fail("No profile creation")
    )
    monkeypatch.setattr(
        isolation_workspace.shutil, "copytree", lambda *args: pytest.fail("No runtime copy")
    )
    work = tmp_path / "work"
    session = IsolationWorkspace(package, work)
    with pytest.raises(ValueError, match="Linked package"):
        with session.prepared():
            pytest.fail("No prepared runtime")
    assert not work.exists() and session.directory is None


def test_only_active_retained_workspace_can_release_its_original_profile(tmp_path, monkeypatch):
    events = []
    package = tmp_path / "package"
    (package / "GazeMouse-CameraWorker").mkdir(parents=True)
    model = package / "_internal/models/face_landmarker.task"
    model.parent.mkdir(parents=True)
    model.write_bytes(b"not loaded")
    temporary = tmp_path / "temporary"
    temporary.mkdir()

    class Profile:
        profile_created = profile_removed = retained_for_review = False

        @contextmanager
        def profile(self, name):
            self.profile_created = True
            try:
                yield object()
            finally:
                assert not self.retained_for_review
                events.append("profile_removed")
                self.profile_removed = True

        def sid_text(self, sid):
            return "S-1-15-2-11-22-33-44-55-66-77"

        def retain_for_review(self):
            self.retained_for_review = True
            events.append("retain_profile")

        def allow_removal_after_cleanup(self):
            assert self.retained_for_review
            self.retained_for_review = False
            events.append("release_profile")

    monkeypatch.setattr(isolation_workspace, "inspect_package", lambda path: None)
    monkeypatch.setattr(isolation_workspace, "WindowsProfile", Profile)
    monkeypatch.setattr(isolation_workspace, "profile_environment", lambda *a: (temporary, {}))
    monkeypatch.setattr(
        IsolationWorkspace, "_acl", lambda self, operation, sid: events.append(operation)
    )
    monkeypatch.setattr(
        isolation_workspace,
        "WindowsResidueInspector",
        lambda *a: SimpleNamespace(inspect=lambda *a: {"status": "no_residue_observed"}),
    )
    workspace = IsolationWorkspace(package, tmp_path / "work")
    with pytest.raises(RuntimeError, match="no_retained_active"):
        workspace.allow_removal_after_cleanup()
    with workspace.prepared():
        with pytest.raises(RuntimeError, match="no_retained_active"):
            workspace.allow_removal_after_cleanup()
        workspace.retain_for_review()
        assert not workspace.report["profile_removed"]
        workspace.allow_removal_after_cleanup()
        assert not workspace.report["cleanup_deferred"]
    assert events == [
        "/grant:r",
        "retain_profile",
        "release_profile",
        "/remove:g",
        "profile_removed",
    ]
    assert workspace.report["profile_removed"] and workspace.report["test_acl_removed"]
    before = list(events)
    with pytest.raises(RuntimeError, match="no_retained_active"):
        workspace.allow_removal_after_cleanup()
    assert events == before


@pytest.fixture
def owned_workspace(tmp_path, monkeypatch):
    monkeypatch.setattr("gaze_mouse.tracking.CAMERA_PRIVACY_BLOCK", ERRORS["privacy_blocked"])
    events, faults, sessions = [], {}, []
    package, work = tmp_path / "package", tmp_path / "work"
    (package / "GazeMouse-CameraWorker").mkdir(parents=True)
    model = package / "_internal/models/face_landmarker.task"
    model.parent.mkdir(parents=True)
    model.write_bytes(b"never loaded or inferred")
    temporary = tmp_path / "temporary"
    temporary.mkdir()
    api = WindowsProfile.__new__(WindowsProfile)
    api._used = False

    def create(name, *args):
        events.append(("profile_create", name))
        return 0

    def delete(name):
        assert events.index("acl_remove_success") >= 0
        events.append(("profile_delete", name))
        return -1 if faults.get("delete") else 0

    api.userenv = SimpleNamespace(
        CreateAppContainerProfile=create, DeleteAppContainerProfile=delete
    )
    api.security = SimpleNamespace(FreeSid=lambda sid: events.append("free_sid"))
    api.sid_text = lambda sid: "S-1-15-2-11-22-33-44-55-66-77"
    monkeypatch.setattr(isolation_workspace, "inspect_package", lambda *args: None)
    monkeypatch.setattr(isolation_workspace, "WindowsProfile", lambda: api)
    monkeypatch.setattr(isolation_workspace, "profile_environment", lambda *args: (temporary, {}))
    monkeypatch.setattr(
        isolation_workspace,
        "WindowsResidueInspector",
        lambda *args: SimpleNamespace(
            inspect=lambda *args: {
                "status": "no_residue_observed" if api.profile_removed else "residue_observed"
            }
        ),
    )

    def acl(self, operation, identity):
        self._check_directory()
        if operation == "/grant:r":
            events.append("acl_grant")
        else:
            assert operation == "/remove:g" and identity == "*S-1-15-2-11-22-33-44-55-66-77"
            events.append("acl_remove_attempt")
            if faults.get("acl"):
                raise OSError("acl_cleanup_failed")
            events.append("acl_remove_success")

    monkeypatch.setattr(IsolationWorkspace, "_acl", acl)

    class Worker:
        process = None

        def __init__(self, *args, **kwargs):
            pass

        def start(self):
            events.append("worker_start")

        def poll(self):
            return "error", ERRORS["privacy_blocked"]

        def close(self):
            events.append("worker_stopped")

    monkeypatch.setattr(session_module, "CameraWorker", Worker)

    def session():
        value = CameraSession(0, package, work, purpose=CameraPurpose.BLOCKED_CHECK)
        sessions.append(value)
        return value

    yield SimpleNamespace(
        api=api,
        events=events,
        faults=faults,
        session=session,
        package=package,
        work=work,
    )
    faults.clear()
    for value in sessions:
        value.close()
        assert value.wait(3)
        if value._workspace_lease is not None and not value._workspace_cleanup_failed:
            directory = value._workspace.directory
            value._workspace._directory_identity = (
                directory.stat().st_dev,
                directory.stat().st_ino,
            )
            value.retry_cleanup()


@pytest.mark.parametrize("fault", ["acl", "delete"])
def test_live_session_retries_real_workspace_cleanup_without_consuming_creation_context(
    owned_workspace, fault
):
    state = owned_workspace
    state.faults[fault] = True
    session = state.session()
    session.start()
    assert session.wait(3) and session.state is CameraState.FAILED
    workspace = session._workspace
    assert session._workspace_lease is not None and not session._workspace_cleanup_failed
    assert workspace._profile is state.api and state.api._active_profile
    assert state.api.retained_for_review and "free_sid" not in state.events
    assert session.diagnostics()["profile_created"]
    assert session.diagnostics()["failure_stage"] == (
        "acl_removing" if fault == "acl" else "profile_removing"
    )
    if fault == "acl":
        assert not any(
            isinstance(event, tuple) and event[0] == "profile_delete" for event in state.events
        )
    state.faults[fault] = False
    session.retry_cleanup()
    report = session.diagnostics()
    assert not report["cleanup_owner_retained"] and report["cleanup_retry_complete"]
    assert report["profile_removed"] and report["test_acl_removed"]
    assert report["cleanup_observation"] == {"status": "no_residue_observed"}
    assert session.state is CameraState.FAILED  # Preserve the initial session error.
    assert not state.api._active_profile and state.events.count("free_sid") == 1
    assert state.events.count("worker_stopped") == 1
    assert state.events.count("acl_remove_success") == 1
    deletions = [
        event[1]
        for event in state.events
        if isinstance(event, tuple) and event[0] == "profile_delete"
    ]
    assert len(deletions) == (2 if fault == "delete" else 1)
    assert set(deletions) == {state.api._created_name}
    assert read_state(workspace.directory / STATE_FILE)["phase"] == CleanupPhase.COMPLETE
    assert not report["network_privacy_verified"] and not report["camera_opened"]


def test_changed_directory_after_acl_removal_cannot_authorize_profile_deletion_retry(
    owned_workspace,
):
    state = owned_workspace
    state.faults["delete"] = True
    session = state.session()
    session.start()
    assert session.wait(3)
    workspace = session._workspace
    assert workspace.report["test_acl_removed"]
    workspace._directory_identity = (-1, -1)
    before = list(state.events)
    state.faults["delete"] = False
    with pytest.raises(RuntimeError, match="cleanup_pending"):
        session.retry_cleanup()
    assert state.events == before and session._workspace_lease is not None
    assert state.api._active_profile and not state.api.profile_removed


def test_legacy_context_retains_profile_if_rx_cleanup_fails_instead_of_deleting_it(owned_workspace):
    state = owned_workspace
    workspace = IsolationWorkspace(state.package, state.work)
    with pytest.raises(OSError, match="acl_cleanup_failed"):
        with workspace.prepared():
            state.faults["acl"] = True
    assert workspace.report["cleanup_deferred"] and not workspace.report["profile_removed"]
    assert "free_sid" in state.events and not state.api._active_profile
    assert not any(
        isinstance(event, tuple) and event[0] == "profile_delete" for event in state.events
    )
    before = list(state.events)
    with pytest.raises(RuntimeError, match="requires_review"):
        workspace.cleanup_before_release()
    assert state.events == before


def test_partial_cleanup_journal_is_preserved_and_cannot_advance_profile_deletion(
    owned_workspace, monkeypatch
):
    state = owned_workspace
    original = isolation_workspace.CleanupJournal.mark

    def partial(journal, phase, **kwargs):
        if phase is CleanupPhase.ACL_REMOVED:
            with (journal.directory / (STATE_FILE + ".tmp")).open("xb") as output:
                output.write(b"preserve partial cleanup evidence")
            raise OSError("journal_write_interrupted")
        return original(journal, phase, **kwargs)

    monkeypatch.setattr(isolation_workspace.CleanupJournal, "mark", partial)
    session = state.session()
    session.start()
    assert session.wait(3)
    workspace = session._workspace
    pending = workspace.directory / (STATE_FILE + ".tmp")
    try:
        assert session.diagnostics()["cleanup_owner_retained"] and state.api._active_profile
        with pytest.raises(RuntimeError, match="cleanup_pending"):
            session.retry_cleanup()
        assert pending.read_bytes() == b"preserve partial cleanup evidence"
        assert state.events.count("acl_remove_success") == 1
        assert not any(
            isinstance(event, tuple) and event[0] == "profile_delete" for event in state.events
        )
    finally:
        # Model-only manual review: preserve the partial artifact, then free the
        # fixture's in-memory owner. Production must not perform this repair.
        pending.rename(workspace.directory / "preserved-partial-cleanup-evidence")
        monkeypatch.setattr(isolation_workspace.CleanupJournal, "mark", original)
        session.retry_cleanup()
