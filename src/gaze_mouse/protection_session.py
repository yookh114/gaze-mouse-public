"""Unelevated GUI session. Only the separate, authenticated helper owns WFP/camera."""

import copy
import threading
import time
from uuid import uuid4

from .camera_preview import CameraPreviewFrame
from .camera_protection import decode_reply
from .camera_protocol import ERRORS
from .camera_session import CameraPurpose, CameraSession, CameraState
from .protection_protocol import ProtectionCommand, ProtectionRequest
from .windows_protection_launch import ProtectionLaunch

_PREVIEW_REQUEST_INTERVAL = 0.125


class ProtectedCameraSession(CameraSession):
    """Reuse UI cancellation/freshness semantics; never use GUI-supplied runtime paths.

    package/work remain constructor-compatible for diagnostics and existing UI
    callers, but are not transmitted or used by the administrator helper.
    """

    def __init__(
        self,
        camera,
        package,
        work,
        *,
        purpose=CameraPurpose.CAPTURE,
        performance=None,
        policy_consent=False,
    ):
        super().__init__(
            camera,
            package,
            work,
            purpose=purpose,
            performance=performance,
            policy_consent=policy_consent,
        )
        self._cleanup_signal = threading.Event()
        self._abandon_cleanup = threading.Event()
        self._cleanup_retry_requested = False
        self._remote_cleanup_pending = False
        self._performance_stream = object()
        self._preview_since: float | None = None
        self._preview_generation = 0

    def poll_preview(self) -> CameraPreviewFrame | None:
        with self._lock:
            if (
                self._preview_since is None
                and not self._failure
                and self._state in (CameraState.PREPARING, CameraState.RUNNING)
                and not self._cancel.is_set()
            ):
                self._preview_since = time.monotonic()
        return super().poll_preview()

    def discard_preview(self) -> None:
        with self._lock:
            self._preview_since = None
            self._preview_generation += 1
            self._preview = None

    def retry_cleanup(self) -> None:
        """Queue one explicit retry on the existing authenticated session thread."""
        with self._lock:
            if (
                self._state is not CameraState.CLEANUP_PENDING
                or not self.is_alive()
                or self._abandon_cleanup.is_set()
                or self._cleanup_retry_requested
            ):
                raise RuntimeError("protection_cleanup_retry_not_pending")
            self._cleanup_retry_requested = True
            self._state = CameraState.STOPPING
            self._cleanup_signal.set()

    def abandon_cleanup(self) -> None:
        self._abandon_cleanup.set()
        self._cleanup_signal.set()
        super().close()

    def poll(self):
        with self._lock:
            if self._remote_cleanup_pending:
                return None  # No frames or repeated errors may trigger another STOP.
        return super().poll()

    def _wait_for_cleanup(self, exchange, report):
        self._remote_cleanup_pending = True
        self._fail(ERRORS["isolation_cleanup_failed"])
        report["cleanup_owner_retained"] = True
        try:
            while not self._abandon_cleanup.is_set():
                with self._lock:
                    self._state = (
                        CameraState.STOPPING
                        if self._cleanup_retry_requested
                        else CameraState.CLEANUP_PENDING
                    )
                    self._diagnostics = copy.deepcopy(report)
                self._cleanup_signal.wait(1)
                self._cleanup_signal.clear()
                if self._abandon_cleanup.is_set():
                    break
                with self._lock:
                    retry, self._cleanup_retry_requested = self._cleanup_retry_requested, False
                if retry:
                    report["cleanup_retry_attempts"] = report.get("cleanup_retry_attempts", 0) + 1
                # POLL only maintains the authenticated peer's liveness deadline;
                # the owner cannot resume capture or retry cleanup from a poll.
                reply = exchange(
                    ProtectionCommand.RETRY_CLEANUP if retry else ProtectionCommand.POLL
                )
                if reply.cleanup_complete:
                    report["cleanup_owner_retained"] = False
                    return reply
                if reply.state is not CameraState.CLEANUP_PENDING:
                    raise RuntimeError("protection_cleanup_state_changed")
        finally:
            self._remote_cleanup_pending = False
        return None

    def start(self):
        if self.purpose is not CameraPurpose.CAPTURE:
            raise ValueError("protection_session_requires_capture_purpose")
        super().start()

    def _run(self):
        launch = ProtectionLaunch()
        session_id, sequence = uuid4().hex, 0
        started = healthy = cleanup_confirmed = False
        report = {
            "check_kind": "protected-camera-session",
            "helper_started": False,
            "cleanup_owner_retained": False,
            "network_privacy_verified": False,
            "camera_opened": None,
        }

        def exchange(command):
            nonlocal sequence, healthy
            request = ProtectionRequest(
                session_id,
                sequence,
                command,
                self.camera if command is ProtectionCommand.START else None,
                preview=launch.preview_available if command is ProtectionCommand.START else False,
            )
            healthy = False
            launch.peer.verify(launch.peer.pid)
            launch.connection.write(request.encode(), timeout=5)
            encoded = launch.connection.read(
                timeout=30
                if command in (ProtectionCommand.STOP, ProtectionCommand.RETRY_CLEANUP)
                else 5
            )
            launch.peer.verify(launch.peer.pid)
            reply = decode_reply(encoded, request)
            sequence += 1
            healthy = True
            return reply

        try:
            if self._cancel.is_set():
                return
            launch.start(session_id, elevation_consent=self._policy_consent)
            report["helper_started"] = True
            report["preview_available"] = launch.preview_available
            with self._lock:
                self._diagnostics = copy.deepcopy(report)
            # If cancellation raced with UAC, disconnect without a START command.
            if self._cancel.is_set():
                return
            started = True
            reply = exchange(ProtectionCommand.START)
            last_timestamp = None
            next_preview_at = 0.0
            while not self._cancel.is_set():
                if reply.result is not None:
                    kind, value = reply.result
                    if kind == "error":
                        self._fail(value)
                        break
                    if last_timestamp is not None and value.timestamp <= last_timestamp:
                        raise ValueError("protection_repeated_observation")
                    last_timestamp = value.timestamp
                    now = time.monotonic()
                    if self.performance is not None:
                        self.performance.camera_observation(
                            value.timestamp,
                            now,
                            usable=value.confidence >= 0.6 and 0 <= now - value.timestamp <= 0.25,
                            pipeline=value.pipeline,
                            stream=self._performance_stream,
                        )
                    with self._lock:
                        if not self._cancel.is_set():
                            self._observation = value
                            report["camera_opened"] = True
                if reply.state not in (CameraState.PREPARING, CameraState.RUNNING):
                    raise RuntimeError("protection_session_ended_unexpectedly")
                with self._lock:
                    if not self._cancel.is_set():
                        self._state = reply.state
                    preview_since, preview_generation = (
                        self._preview_since,
                        self._preview_generation,
                    )
                if (
                    launch.preview_available
                    and preview_since is not None
                    and reply.state is CameraState.RUNNING
                    and not self._cancel.is_set()
                    and time.monotonic() >= next_preview_at
                ):
                    next_preview_at = time.monotonic() + _PREVIEW_REQUEST_INTERVAL
                    preview_reply = exchange(ProtectionCommand.PREVIEW)
                    if preview_reply.result is not None:
                        kind, frame = preview_reply.result
                        if kind != "preview":
                            raise RuntimeError("protection_preview_failed")
                        with self._lock:
                            if (
                                not self._cancel.is_set()
                                and self._preview_generation == preview_generation
                                and frame.timestamp >= preview_since
                            ):
                                self._preview = frame
                if self._cancel.wait(0.01):
                    break
                reply = exchange(ProtectionCommand.POLL)
        except Exception:
            self._fail(ERRORS["isolation_failed"])
        finally:
            with self._lock:
                self._state = CameraState.STOPPING
                self._observation = None
                self._preview = None
                self._preview_since = None
            try:
                try:
                    if started and healthy:
                        reply = exchange(ProtectionCommand.STOP)
                        if reply.state is CameraState.CLEANUP_PENDING:
                            reply = self._wait_for_cleanup(exchange, report)
                        cleanup_confirmed = reply is not None and reply.cleanup_complete
                        if reply is not None and reply.state is CameraState.FAILED:
                            self._fail(
                                reply.result[1] if reply.result else ERRORS["isolation_failed"]
                            )
                finally:
                    # Even a malformed STOP reply must disconnect the peer and
                    # attempt handle cleanup, without replaying the command.
                    launch.close()
                if started and not cleanup_confirmed:
                    raise RuntimeError("protection_remote_cleanup_unconfirmed")
            except Exception:
                self._retained_worker = launch
                report["cleanup_owner_retained"] = True
                self._fail(ERRORS["isolation_cleanup_failed"])
            with self._lock:
                self._diagnostics = report
                self._state = CameraState.FAILED if self._failure else CameraState.CLOSED
            self._done.set()
