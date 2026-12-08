"""Background isolation/worker owner. UI callers never create native profiles inline."""

import copy
import json
import math
import threading
import time
from contextlib import ExitStack
from enum import StrEnum
from pathlib import Path

from .camera_network_policy_design import PolicyLifetime, PreparationState
from .camera_policy_journal import ProtectedPolicyJournal, WindowsJournalCodec
from .camera_preview import CameraPreviewFrame
from .camera_protocol import ERRORS
from .camera_worker import CameraWorker
from .core import FrameObservation
from .isolation_workspace import IsolationWorkspace, PreparationCancelled
from .performance import PerformanceRecorder
from .windows_bfe_monitor import WindowsBfeMonitor
from .windows_camera_policy import OwnershipPlan, native_camera_policy
from .windows_isolation import DeviceAccess
from .windows_process import WindowsCameraProcess


class CameraPurpose(StrEnum):
    CAPTURE = "capture"
    BLOCKED_CHECK = "blocked-check"
    SYNTHETIC_CHECK = "synthetic-check"


class CameraState(StrEnum):
    IDLE = "idle"
    PREPARING = "preparing"
    RUNNING = "running"
    STOPPING = "stopping"
    CLEANUP_PENDING = "cleanup_pending"
    CLOSED = "closed"
    FAILED = "failed"


CAPTURE_CONSENT_REQUIRED = "카메라 보호 정책 동의 필요 · 준비를 시작하지 않았습니다."


class CleanupPendingError(RuntimeError):
    """Known live-owned cleanup is incomplete; no success acknowledgment is allowed."""


class CameraSession:
    def __init__(
        self,
        camera: int,
        package: Path,
        work: Path,
        *,
        purpose: CameraPurpose = CameraPurpose.CAPTURE,
        performance: PerformanceRecorder | None = None,
        policy_consent: bool = False,
        preview: bool = False,
    ):
        if type(camera) is not int or not 0 <= camera <= 10:
            raise ValueError("invalid_camera")
        if not isinstance(purpose, CameraPurpose):
            raise ValueError("invalid_camera_purpose")
        if type(policy_consent) is not bool or (
            policy_consent and purpose is not CameraPurpose.CAPTURE
        ):
            raise ValueError("invalid_camera_policy_consent")
        if performance is not None and (
            not isinstance(performance, PerformanceRecorder) or purpose is not CameraPurpose.CAPTURE
        ):
            raise ValueError("invalid_session_performance_recorder")
        self.performance = performance
        if type(preview) is not bool or (preview and purpose is not CameraPurpose.CAPTURE):
            raise ValueError("invalid_camera_preview_mode")
        self.preview_enabled = preview
        self.camera = camera
        self.package = package
        self.work = work
        self.purpose = purpose
        self._policy_consent = policy_consent
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._done = threading.Event()
        self._thread = None
        self._state = CameraState.IDLE
        self._failure = None
        self._observation = None
        self._preview: CameraPreviewFrame | None = None
        self._diagnostics = {}
        self._retained_worker = None
        self._retained_service_monitor = None
        self._retained_codec = None
        self._workspace = None
        self._workspace_lease = None
        self._workspace_deferred = False
        self._workspace_cleanup_failed = False
        self._cleanup_retry_lock = threading.Lock()

    @property
    def state(self) -> CameraState:
        with self._lock:
            return self._state

    def diagnostics(self) -> dict:
        with self._lock:
            return copy.deepcopy(self._diagnostics)

    def start(self) -> None:
        from .tracking import CAMERA_PRIVACY_BLOCK

        with self._lock:
            if self._state is not CameraState.IDLE:
                raise RuntimeError("camera_session_cannot_be_restarted")
            if self.purpose is CameraPurpose.BLOCKED_CHECK and not CAMERA_PRIVACY_BLOCK:
                raise RuntimeError("session_check_requires_camera_privacy_block")
            if self.purpose is CameraPurpose.CAPTURE and CAMERA_PRIVACY_BLOCK:
                self._failure = ERRORS["privacy_blocked"]
                self._state = CameraState.FAILED
                self._done.set()
                return
            if self.purpose is CameraPurpose.CAPTURE and not self._policy_consent:
                self._failure = CAPTURE_CONSENT_REQUIRED
                self._state = CameraState.FAILED
                self._done.set()
                return
            self._state = CameraState.PREPARING
            self._thread = threading.Thread(target=self._run, name="camera-session", daemon=False)
            try:
                self._thread.start()
            except RuntimeError:
                self._thread = None
                self._failure = ERRORS["isolation_failed"]
                self._state = CameraState.FAILED
                self._done.set()

    def _fail(self, error: str) -> None:
        with self._lock:
            self._failure = error
            self._observation = None
            self._preview = None

    def _worker_cleanup_status(self, report: dict) -> bool:
        worker = self._retained_worker
        if worker is None:
            return True
        report["worker_stopped"] = bool(
            worker.process is None
            or (isinstance(worker.process, WindowsCameraProcess) and worker.process.closed)
        )
        report["pipes_closed"] = bool(
            worker.process is None
            or (
                (worker.process.stdin is None or worker.process.stdin.closed)
                and (worker.process.stdout is None or worker.process.stdout.closed)
            )
        )
        policy_retained = (
            self.purpose is CameraPurpose.CAPTURE
            and worker.process is not None
            and worker.policy_report()["cleanup_owner_retained"]
        )
        return report["worker_stopped"] and report["pipes_closed"] and not policy_retained

    def _cleanup_resources(self, report: dict) -> None:
        # Stop the whole Job and remove owned policy before freeing the monitor,
        # journal codec, or still-active workspace. Failed steps remain owned.
        if self._retained_worker is not None:
            try:
                self._retained_worker.close()
            finally:
                stopped = self._worker_cleanup_status(report)
            if not stopped:
                raise RuntimeError("camera_session_worker_cleanup_pending")
            self._retained_worker = None
        if self._retained_service_monitor is not None:
            self._retained_service_monitor.close()
            if not self._retained_service_monitor.closed:
                raise RuntimeError("camera_session_monitor_cleanup_pending")
            report["bfe_monitor_closed"] = True
            self._retained_service_monitor = None
        if self._retained_codec is not None:
            self._retained_codec.close()
            self._retained_codec = None
        if self._workspace_lease is not None:
            if self._workspace_deferred:
                self._workspace.allow_removal_after_cleanup()
                self._workspace_deferred = False
            self._workspace.cleanup_before_release()
            lease, self._workspace_lease = self._workspace_lease, None
            try:
                lease.close()
            except BaseException:
                # A consumed generator context cannot be replayed. Preserve the
                # owner/evidence for review rather than pretending a retry worked.
                self._workspace_cleanup_failed = True
                raise

    def _cleanup_report(self, report: dict) -> None:
        self._worker_cleanup_status(report)
        if self._retained_service_monitor is not None:
            report["bfe_monitor_closed"] = self._retained_service_monitor.closed
        if self._workspace is not None:
            report.update(self._workspace.report)
        profile_pending = report.get("profile_created") and not (
            report.get("profile_removed")
            and report.get("test_acl_removed")
            and report.get("cleanup_observation", {}).get("status") == "no_residue_observed"
        )
        report["cleanup_owner_retained"] = bool(
            self._retained_worker is not None
            or self._retained_service_monitor is not None
            or self._retained_codec is not None
            or self._workspace_lease is not None
            or self._workspace_cleanup_failed
            or profile_pending
        )
        if self._workspace_lease is not None and not self._workspace_deferred:
            if self._retained_worker is not None:
                self._workspace.stage = "worker_stop_unconfirmed"
            try:
                self._workspace.retain_for_review()
            except RuntimeError:
                self._workspace_cleanup_failed = True
                self._fail(ERRORS["isolation_cleanup_failed"])
            else:
                self._workspace_deferred = True
            report.update(self._workspace.report)

    def retry_cleanup(self) -> None:
        """Explicit local-owner retry; never reconstruct ownership or resume capture."""
        if not self._cleanup_retry_lock.acquire(blocking=False):
            raise RuntimeError("camera_session_cleanup_retry_in_progress")
        try:
            with self._lock:
                if (
                    not self._done.is_set()
                    or self.is_alive()
                    or not self._diagnostics.get("cleanup_owner_retained")
                ):
                    raise RuntimeError("camera_session_cleanup_retry_not_pending")
                if (
                    self._workspace is None
                    or self._workspace_cleanup_failed
                    or not any(
                        owner is not None
                        for owner in (
                            self._retained_worker,
                            self._retained_service_monitor,
                            self._retained_codec,
                            self._workspace_lease,
                        )
                    )
                ):
                    raise RuntimeError("camera_session_cleanup_requires_review")
                report = copy.deepcopy(self._diagnostics)
                self._state = CameraState.STOPPING
                self._observation = None
                self._done.clear()
            self._cancel.set()
            report["cleanup_retry_attempts"] = report.get("cleanup_retry_attempts", 0) + 1
            try:
                try:
                    self._cleanup_resources(report)
                except Exception:
                    self._fail(ERRORS["isolation_cleanup_failed"])
                finally:
                    self._cleanup_report(report)
                report["cleanup_retry_complete"] = not report["cleanup_owner_retained"]
                report["failure_stage"] = self._workspace.stage if self._failure else None
                try:
                    name = f"session-cleanup-retry-{report['cleanup_retry_attempts']}.json"
                    with (self._workspace.directory / name).open("x", encoding="utf-8") as output:
                        json.dump(report, output, indent=2)
                except OSError:
                    report.update(
                        cleanup_owner_retained=True,
                        cleanup_retry_complete=False,
                        failure_stage="session_report",
                    )
                    self._fail(ERRORS["isolation_cleanup_failed"])
            finally:
                with self._lock:
                    self._diagnostics = report
                    self._state = CameraState.FAILED if self._failure else CameraState.CLOSED
                self._done.set()
            if not report.get("cleanup_retry_complete"):
                raise CleanupPendingError("camera_session_cleanup_pending")
        finally:
            self._cleanup_retry_lock.release()

    def _run(self) -> None:
        device = (
            DeviceAccess.NONE
            if self.purpose is CameraPurpose.BLOCKED_CHECK
            else DeviceAccess.WEBCAM
        )
        workspace = IsolationWorkspace(self.package, self.work, device=device)
        self._workspace = workspace
        self._workspace_lease = ExitStack()
        worker = None
        report = {
            "check_kind": "camera-isolation-session",
            "purpose": self.purpose.value,
            "worker_guard_available": False,
            "appcontainer_token_verified": False,
            "privacy_block_observed": False,
            "worker_stopped": True,
            "pipes_closed": True,
            "network_privacy_verified": False,
            "device_access": device.value,
            "blank_observations_received": 0,
            "cleanup_owner_retained": False,
            "camera_opened": None if self.purpose is CameraPurpose.CAPTURE else False,
        }
        started = time.monotonic()
        try:
            try:
                isolation = self._workspace_lease.enter_context(
                    workspace.prepared(cancellation=self._cancel)
                )
                if self._cancel.is_set():
                    raise PreparationCancelled("camera_session_cancelled")
                worker = CameraWorker(
                    self.camera,
                    isolation.runtime / "_internal/models/face_landmarker.task",
                    isolation=isolation,
                    synthetic=self.purpose is CameraPurpose.SYNTHETIC_CHECK,
                    performance=self.performance,
                    preview=self.preview_enabled,
                )
                self._retained_worker = worker
                try:
                    if self.purpose is CameraPurpose.CAPTURE:
                        plan = OwnershipPlan(isolation.policy, PolicyLifetime.NONPERSISTENT)
                        codec = WindowsJournalCodec()
                        self._retained_codec = codec
                        journal = ProtectedPolicyJournal(workspace.directory, codec)
                        engine = native_camera_policy(plan, journal)
                        service_monitor = WindowsBfeMonitor()
                        self._retained_service_monitor = service_monitor
                        service_monitor.start()
                        worker.prepare_policy(engine, service_monitor=service_monitor)
                        if self._cancel.is_set():
                            raise PreparationCancelled("camera_session_cancelled")
                        worker.activate_policy()
                    else:
                        worker.start()
                    report["worker_guard_available"] = isinstance(
                        worker.process, WindowsCameraProcess
                    )
                    report["appcontainer_token_verified"] = bool(
                        report["worker_guard_available"] and worker.process.isolation_verified
                    )
                    if worker.process is not None and not report["appcontainer_token_verified"]:
                        raise RuntimeError("camera_session_unguarded_worker")
                    with self._lock:
                        if not self._cancel.is_set():
                            self._state = CameraState.RUNNING
                    while not self._cancel.is_set():
                        result = worker.poll()
                        if self.purpose is CameraPurpose.CAPTURE:
                            preview = worker.poll_preview()
                            if preview is not None or self._preview is not None:
                                with self._lock:
                                    if preview is not None and not self._cancel.is_set():
                                        self._preview = preview
                                    elif (
                                        self._preview is not None
                                        and time.monotonic() - self._preview.timestamp > 1
                                    ):
                                        self._preview = None
                        if result is not None:
                            kind, value = result
                            if kind == "error":
                                if (
                                    self.purpose is CameraPurpose.BLOCKED_CHECK
                                    and value == ERRORS["privacy_blocked"]
                                ):
                                    report["privacy_block_observed"] = True
                                else:
                                    self._fail(value)
                                break
                            if self.purpose is CameraPurpose.BLOCKED_CHECK:
                                raise RuntimeError("session_check_received_observation")
                            if self.purpose is CameraPurpose.SYNTHETIC_CHECK:
                                if value.confidence or value.features:
                                    raise RuntimeError("synthetic_session_received_nonblank")
                                report["blank_observations_received"] += 1
                                if report["blank_observations_received"] == 3:
                                    break
                                continue
                            with self._lock:
                                if not self._cancel.is_set():
                                    report["camera_opened"] = True
                                    self._observation = value
                        self._cancel.wait(0.01)
                finally:
                    with self._lock:
                        self._state = CameraState.STOPPING
                        self._observation = None
                        self._preview = None
            finally:
                uncertain_policy_cleanup = (
                    worker is not None
                    and self.purpose is CameraPurpose.CAPTURE
                    and worker.process is not None
                    and worker.policy_report()["state"] == PreparationState.FAILED.value
                )
                if not uncertain_policy_cleanup:
                    self._cleanup_resources(report)
        except PreparationCancelled:
            pass  # Cancellation is not permission to retry without isolation.
        except Exception:
            # Thread boundary: publish a stable error, never leak arbitrary native messages.
            if self._failure is None:
                self._fail(ERRORS["isolation_failed"])
        finally:
            self._cleanup_report(report)
            if report["cleanup_owner_retained"]:
                self._fail(ERRORS["isolation_cleanup_failed"])
            report["elapsed_ms"] = round((time.monotonic() - started) * 1000)
            report["failure_stage"] = workspace.stage if self._failure else None
            if workspace.directory is not None:
                try:
                    with (workspace.directory / "session-report.json").open(
                        "x", encoding="utf-8"
                    ) as output:
                        json.dump(report, output, indent=2)
                except OSError:
                    report["failure_stage"] = "session_report"
                    self._fail(ERRORS["isolation_cleanup_failed"])
            with self._lock:
                self._diagnostics = report
                self._state = CameraState.FAILED if self._failure else CameraState.CLOSED
            self._done.set()

    def poll(self) -> tuple[str, FrameObservation | str] | None:
        with self._lock:
            if self._failure:
                return "error", self._failure
            if self._cancel.is_set() or self._state is not CameraState.RUNNING:
                return None
            value, self._observation = self._observation, None
        if value is None:
            return None
        now = time.monotonic()
        if not 0 <= now - value.timestamp < 0.25:
            value = FrameObservation(now, 0)
        return "observation", value

    def poll_preview(self) -> CameraPreviewFrame | None:
        with self._lock:
            frame, self._preview = self._preview, None
            if self._failure or self._cancel.is_set() or self._state is not CameraState.RUNNING:
                return None
            worker = self._retained_worker if self.preview_enabled else None
        if worker is not None:
            worker.request_preview()
        return frame if frame is not None and 0 <= time.monotonic() - frame.timestamp <= 1 else None

    def is_alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def close(self) -> None:
        """Request cancellation immediately; the UI must keep this owner until it stops."""
        self._cancel.set()
        with self._lock:
            self._observation = None
            self._preview = None
            if self._state is CameraState.IDLE:
                self._state = CameraState.CLOSED
                self._done.set()
            elif self.is_alive():
                self._state = CameraState.STOPPING

    def abandon_cleanup(self) -> None:
        """Stop without authorizing a cleanup retry; retained owners remain retained."""
        self.close()

    def wait(self, timeout: float) -> bool:
        if (
            type(timeout) not in (int, float)
            or not math.isfinite(timeout)
            or not 0 <= timeout <= 60
        ):
            raise ValueError("invalid_session_wait_timeout")
        deadline = time.monotonic() + timeout
        if not self._done.wait(timeout):
            return False
        if self._thread is not None:
            self._thread.join(timeout=max(0, deadline - time.monotonic()))
        return not self.is_alive()
