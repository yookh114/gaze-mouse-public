"""One camera session in a separate protection owner, never a generic admin RPC.

The host must authenticate the live pipe peer and hold the protected runtime lease
before calling serve(). Native activation stays blocked independently of consent.
"""

import json
from dataclasses import dataclass

from .camera_preview import MAX_PREVIEW_MESSAGE_BYTES, decode_preview, encode_preview
from .camera_protocol import ERRORS, decode_message, encode_message
from .camera_session import CameraPurpose, CameraSession, CameraState, CleanupPendingError
from .protection_protocol import ProtectionCommand, decode_request

_retained_owners = set()


@dataclass(frozen=True)
class ProtectionReply:
    state: CameraState
    result: tuple | None
    cleanup_complete: bool = False


class ProtectionOwner:
    """Fixed local session factory; request payloads can never supply executable paths."""

    def __init__(self, runtime, session_id, *, session_factory=CameraSession):
        # Validate the session with the same bounded schema before acquiring resources.
        from .protection_protocol import ProtectionRequest

        ProtectionRequest(session_id, 0, ProtectionCommand.START, 0)
        self._runtime, self._id, self._factory = runtime, session_id, session_factory
        self._sequence = 0
        self._session = None
        self._used = False
        self._cleanup_started = False
        self.cleanup_complete = False
        self._preview_requested = False

    def dispatch(self, encoded):
        request = decode_request(encoded)
        if request.session != self._id or request.sequence != self._sequence:
            raise ValueError("protection_request_out_of_order")
        if request.command is ProtectionCommand.START:
            if self._used:
                raise ValueError("protection_owner_not_reusable")
            self._used = True
            self._preview_requested = request.preview
            self._session = self._factory(
                request.camera,
                self._runtime.directory,
                self._runtime.state_directory,
                purpose=CameraPurpose.CAPTURE,
                policy_consent=True,
                **({"preview": True} if request.preview else {}),
            )
            self._session.start()
        elif self._session is None or self.cleanup_complete:
            raise ValueError("protection_session_not_active")
        elif request.command is ProtectionCommand.RETRY_CLEANUP and not self._cleanup_started:
            raise ValueError("protection_cleanup_retry_not_pending")
        elif request.command is ProtectionCommand.STOP and self._cleanup_started:
            raise ValueError("protection_cleanup_requires_explicit_retry")
        elif request.command is ProtectionCommand.PREVIEW and not self._preview_requested:
            raise ValueError("protection_preview_not_requested")
        if request.command in (ProtectionCommand.STOP, ProtectionCommand.RETRY_CLEANUP):
            try:
                if request.command is ProtectionCommand.STOP:
                    self.close()
                else:
                    self.retry_cleanup()
            except CleanupPendingError:
                if not self._cleanup_started or self.cleanup_complete:
                    raise
        pending = self._cleanup_started and not self.cleanup_complete
        state = CameraState.CLEANUP_PENDING if pending else self._session.state
        if pending:
            result = ("error", ERRORS["isolation_cleanup_failed"])
        elif request.command is ProtectionCommand.PREVIEW:
            frame = self._session.poll_preview()
            result = None if frame is None else ("preview", frame)
        else:
            result = self._session.poll()
        if result is not None:
            kind, value = result
            if kind == "error":
                value = next(
                    (key for key, text in ERRORS.items() if text == value), "isolation_failed"
                )
            result = json.loads(
                encode_preview(value) if kind == "preview" else encode_message(kind, value)
            )
        reply = json.dumps(
            {
                "v": 1,
                "session": self._id,
                "sequence": self._sequence,
                "state": state.value,
                "result": result,
                "cleanup_complete": self.cleanup_complete,
            },
            allow_nan=False,
            separators=(",", ":"),
        ).encode("ascii")
        limit = (
            MAX_PREVIEW_MESSAGE_BYTES + 1024
            if request.command is ProtectionCommand.PREVIEW
            else 4096
        )
        if len(reply) > limit:
            raise ValueError("protection_reply_oversize")
        self._sequence += 1
        return reply

    def close(self):
        if self.cleanup_complete:
            return
        if self._cleanup_started:
            raise CleanupPendingError("protection_camera_cleanup_pending")
        self._cleanup_started = True
        _retained_owners.add(self)
        if self._session is not None:
            self._session.close()
            if not self._session.wait(10) or self._session.state not in (
                CameraState.CLOSED,
                CameraState.FAILED,
            ):
                _retained_owners.add(self)
                raise CleanupPendingError("protection_camera_stop_pending")
            report = self._session.diagnostics()
            if report.get("cleanup_owner_retained") or (
                report.get("profile_created")
                and not (
                    report.get("profile_removed")
                    and report.get("test_acl_removed")
                    and report.get("cleanup_observation", {}).get("status") == "no_residue_observed"
                )
            ):
                _retained_owners.add(self)
                raise CleanupPendingError("protection_camera_cleanup_pending")
        self.cleanup_complete = True
        _retained_owners.discard(self)

    def retry_cleanup(self):
        """Explicit same-live-owner retry; no saved JSON creates deletion authority."""
        if self.cleanup_complete or not self._cleanup_started:
            raise RuntimeError("protection_cleanup_retry_not_pending")
        if self._session is not None and self._session.diagnostics().get("cleanup_owner_retained"):
            self._session.retry_cleanup()
        self._cleanup_started = False
        self.close()


def decode_reply(encoded, request):
    """Reject stale/unbound replies before the GUI may observe camera data."""
    limit = (
        MAX_PREVIEW_MESSAGE_BYTES + 1024 if request.command is ProtectionCommand.PREVIEW else 4096
    )
    if type(encoded) is not bytes or not 0 < len(encoded) <= limit:
        raise ValueError("invalid_protection_reply_size")

    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate_protection_reply_field")
            result[key] = value
        return result

    try:
        value = json.loads(encoded.decode("ascii"), object_pairs_hook=unique)
        if (
            type(value) is not dict
            or set(value) != {"v", "session", "sequence", "state", "result", "cleanup_complete"}
            or type(value["v"]) is not int
            or value["v"] != 1
            or value["session"] != request.session
            or type(value["sequence"]) is not int
            or value["sequence"] != request.sequence
            or type(value["cleanup_complete"]) is not bool
            or (
                value["cleanup_complete"]
                and request.command not in (ProtectionCommand.STOP, ProtectionCommand.RETRY_CLEANUP)
            )
        ):
            raise ValueError("invalid_protection_reply_binding")
        state = CameraState(value["state"])
        stopping = request.command in (ProtectionCommand.STOP, ProtectionCommand.RETRY_CLEANUP)
        pending = state is CameraState.CLEANUP_PENDING
        if (stopping and not pending) and state not in (CameraState.CLOSED, CameraState.FAILED):
            raise ValueError("protection_cleanup_reply_not_stopped")
        result = None
        if value["result"] is not None:
            body = value["result"]
            wire = (json.dumps(body, allow_nan=False) + "\n").encode("ascii")
            if type(body) is dict and body.get("kind") == "preview":
                if (
                    request.command is not ProtectionCommand.PREVIEW
                    or state is not CameraState.RUNNING
                ):
                    raise ValueError("unsolicited_protection_preview")
                result = "preview", decode_preview(wire)
            else:
                result = decode_message(wire)
                if request.command is ProtectionCommand.PREVIEW and result[0] != "error":
                    raise ValueError("invalid_protection_preview_result")
        if pending:
            if (
                request.command is ProtectionCommand.START
                or value["cleanup_complete"]
                or result != ("error", ERRORS["isolation_cleanup_failed"])
            ):
                raise ValueError("invalid_protection_cleanup_pending_reply")
            return ProtectionReply(state, result, False)
        if stopping and not value["cleanup_complete"]:
            raise ValueError("invalid_protection_reply_binding")
        if (
            stopping
            and result is not None
            and (state is not CameraState.FAILED or result[0] != "error")
        ):
            raise ValueError("protection_cleanup_reply_has_invalid_result")
        if result is not None and result[0] == "observation" and state is not CameraState.RUNNING:
            raise ValueError("protection_observation_not_running")
        return ProtectionReply(state, result, value["cleanup_complete"])
    except (UnicodeError, RecursionError, TypeError) as error:
        raise ValueError("invalid_protection_reply") from error


def serve(connection, peer, owner):
    """EOF, bad messages, missed poll deadline, or peer death all stop the owned Job.

    Caller must retain the runtime/pipe/process owners if close raises. A success
    response is not emitted for uncertain cleanup. Never retries with lower trust.
    """
    try:
        while True:
            peer.verify(peer.pid)
            command = connection.read(timeout=5)
            peer.verify(peer.pid)
            reply = owner.dispatch(command)
            peer.verify(peer.pid)
            connection.write(reply, timeout=5)
            if owner.cleanup_complete:
                return
    finally:
        owner.close()
