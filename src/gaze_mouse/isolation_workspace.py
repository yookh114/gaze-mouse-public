"""Single-use staging lease. Callers must stop their worker before leaving the lease."""

import os
import shutil
import subprocess
import tempfile
import threading
import uuid
from contextlib import contextmanager
from pathlib import Path

from .camera_worker import PreparedCameraIsolation
from .isolation_state import CleanupJournal, CleanupPhase
from .package_validation import inspect_package
from .windows_isolation import AppContainerPolicy, DeviceAccess
from .windows_profile import WindowsProfile, profile_environment
from .windows_residue import WindowsResidueInspector


class PreparationCancelled(RuntimeError):
    pass


class IsolationWorkspace:
    """Own only a new runtime copy, profile and RX grant; never reuse saved authority.

    This does not authorize capture or launch a worker. A worker's lifetime must be
    nested inside prepared(), so its process/pipes close before profile removal.
    Retained session owners may keep that context active after their thread stops.
    Copied files and aggregate cleanup evidence remain available after shutdown.
    """

    def __init__(self, package: Path, work: Path, *, device: DeviceAccess = DeviceAccess.NONE):
        if not isinstance(device, DeviceAccess):
            raise ValueError("invalid_isolation_device_access")
        self.package = package
        self.work = work
        self.device = device
        self.directory: Path | None = None
        self.stage = "package_validation"
        self._used = False
        self._profile = None
        self._retained = False
        self._journal = self._acl_identity = None
        self._acl_cleanup_committed = False
        self.report = {
            "profile_created": False,
            "profile_removed": False,
            "test_acl_removed": False,
        }

    def _check_directory(self) -> Path:
        directory = self.directory
        if (
            directory is None
            or directory.is_symlink()
            or directory.is_junction()
            or directory.resolve(strict=True).parent != self.work
            or (directory.stat().st_dev, directory.stat().st_ino) != self._directory_identity
        ):
            raise RuntimeError("isolation_directory_changed")
        return directory

    def _acl(self, operation: str, identity: str) -> None:
        directory = self._check_directory()
        tool = Path(os.environ["SystemRoot"]) / "System32/icacls.exe"
        subprocess.run(
            [str(tool), str(directory), operation, identity],
            check=True,
            timeout=10,
            stdout=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )

    @contextmanager
    def prepared(self, *, cancellation: threading.Event | None = None):
        if self._used:
            raise RuntimeError("isolation_workspace_already_used")
        self._used = True

        def check_cancelled():
            if cancellation is not None and cancellation.is_set():
                raise PreparationCancelled("isolation_preparation_cancelled")

        check_cancelled()
        inspect_package(self.package)
        self.package = self.package.resolve(strict=True)
        check_cancelled()
        if not self.work.is_absolute() or any(
            path.is_symlink() or path.is_junction() for path in (self.work, *self.work.parents)
        ):
            raise ValueError("invalid_isolation_work_directory")
        self.work.mkdir(parents=True, exist_ok=True)
        self.work = self.work.resolve(strict=True)
        directory = Path(tempfile.mkdtemp(prefix="isolation-probe-", dir=self.work))
        self.directory = directory
        self._directory_identity = (directory.stat().st_dev, directory.stat().st_ino)
        runtime = directory / "runtime"
        self.stage = "runtime_copy"
        shutil.copytree(self.package / "GazeMouse-CameraWorker", runtime)
        model = runtime / "_internal/models/face_landmarker.task"
        model.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(self.package / "_internal/models/face_landmarker.task", model)
        name = "GazeMouse.Probe." + uuid.uuid4().hex
        journal = CleanupJournal(directory, name)
        self._journal = journal
        self.report["profile_name"] = name
        api = None
        try:
            self.stage = "profile_creating"
            check_cancelled()
            api = WindowsProfile()
            self._profile = api
            journal.mark(CleanupPhase.PROFILE_CREATING)
            profile = (
                api.profile(name)
                if self.device is DeviceAccess.NONE
                else api.profile(name, device=self.device)
            )
            with profile as sid:
                self.report["profile_created"] = api.profile_created
                sid_string = api.sid_text(sid)
                policy = AppContainerPolicy(sid_string, device=self.device)
                journal.mark(CleanupPhase.PROFILE_CREATED, sid=sid_string)
                identity = "*" + sid_string
                self._acl_identity = identity
                try:
                    self.stage = "acl_granting"
                    check_cancelled()
                    journal.mark(CleanupPhase.ACL_GRANTING)
                    self._acl("/grant:r", identity + ":(OI)(CI)(RX)")
                    journal.mark(CleanupPhase.ACTIVE)
                    self.stage = "profile_environment"
                    temporary, _ = profile_environment(api, sid)
                    check_cancelled()
                    self.stage = "blocked_worker"
                    yield PreparedCameraIsolation(runtime, temporary, policy)
                finally:
                    operation_stage = self.stage
                    # Attempt removal even if the grant call partially changed the DACL.
                    if not self._retained:
                        try:
                            self._remove_acl()
                        except BaseException:
                            # A failed RX removal must not trigger unconditional
                            # profile deletion as this legacy context unwinds.
                            api.retain_for_review()
                            self._retained = True
                            self.report["cleanup_deferred"] = True
                            raise
                    self.stage = operation_stage
        finally:
            if api is not None:
                self.report.update(
                    profile_created=api.profile_created, profile_removed=api.profile_removed
                )
                if (
                    api.profile_created
                    and not api.profile_removed
                    and self.report["test_acl_removed"]
                ):
                    self.stage = "profile_removing"
                self._profile = None
            try:
                if self.report["profile_removed"] and self.report["test_acl_removed"]:
                    operation_stage = self.stage
                    self.stage = "cleanup_journal"
                    journal.mark(CleanupPhase.COMPLETE)
                    self.stage = operation_stage
            finally:
                try:
                    inspector = WindowsResidueInspector(
                        Path(os.environ["LOCALAPPDATA"]) / "Packages"
                    )
                    self.report["cleanup_observation"] = inspector.inspect(
                        directory, name, journal.sid
                    )
                except OSError, RuntimeError, ValueError:
                    self.report["cleanup_observation"] = {
                        "status": "incomplete",
                        "reason": "inspection_failed",
                    }

    def retain_for_review(self):
        if self._profile is None:
            raise RuntimeError("no_active_isolation_profile")
        self._profile.retain_for_review()
        self._retained = True
        self.report["cleanup_deferred"] = True

    def allow_removal_after_cleanup(self) -> None:
        """Release only this still-active lease after worker/policy cleanup was verified."""
        if self._profile is None or not self._retained:
            raise RuntimeError("no_retained_active_isolation_profile")
        self._profile.allow_removal_after_cleanup()
        self._retained = False
        self.report["cleanup_deferred"] = False

    def _remove_acl(self) -> None:
        if self._journal is None or self._acl_identity is None:
            raise RuntimeError("isolation_acl_owner_missing")
        self._check_directory()
        if not self.report["test_acl_removed"]:
            self.stage = "acl_removing"
            self._acl("/remove:g", self._acl_identity)
            self.report["test_acl_removed"] = True
        if not self._acl_cleanup_committed:
            self.stage = "cleanup_journal"
            self._journal.mark(CleanupPhase.ACL_REMOVED)
            self._acl_cleanup_committed = True

    def cleanup_before_release(self) -> None:
        """Keep the original profile context active if RX/profile removal fails."""
        if self._profile is None:
            if not self.report["profile_created"] or self.report["profile_removed"]:
                return
            raise RuntimeError("isolation_cleanup_requires_review")
        self._remove_acl()
        self.stage = "profile_removing"
        self._profile.remove_after_cleanup()
        self.report.update(
            profile_created=self._profile.profile_created,
            profile_removed=self._profile.profile_removed,
        )
