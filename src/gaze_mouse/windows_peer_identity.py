"""Read-only token checks for pinned pipe peers, not runtime/source authentication.

Never impersonates, elevates, changes a token/Job/ACL, or opens WFP. Identity stays
in memory; callers must not serialize the private baseline or raw token fields.
"""

import ctypes as c
from ctypes import wintypes as w
from dataclasses import dataclass
from enum import Enum

from .windows_isolation import (
    IsolationError,
    SidAndAttributes,
    TokenGroups,
    _security,
    _token_information,
    _validated_sid,
)
from .windows_local_pipe import LocalPipeError, ProcessPin, _api, _require

_ADMINISTRATORS = b"\x01\x02\x00\x00\x00\x00\x00\x05\x20\x00\x00\x00\x20\x02\x00\x00"
_retained_tokens = set()


class PeerRequirement(Enum):
    PROBE = 1
    ELEVATED_RECOVERY = 2


class ProtectionRole(Enum):
    GUI = 1
    HELPER = 2


class PeerTokenCleanupPending(LocalPipeError):
    def __init__(self, owner):
        self.owner = owner
        super().__init__("peer_token_cleanup_pending")


class _TokenOwner:
    def __init__(self, kernel):
        self._kernel, self._handle = kernel, None

    def close(self):
        if self._handle is not None:
            if not self._kernel.CloseHandle(self._handle):
                _retained_tokens.add(self)
                raise PeerTokenCleanupPending(self)
            self._handle = None
        _retained_tokens.discard(self)


@dataclass(frozen=True, repr=False)
class _Identity:
    user: bytes
    logon: bytes
    session: int
    integrity: int
    elevated: bool
    administrator: bool
    app_container: bool


def _sid(security, buffer, size, pointer, offset):
    pointer = _validated_sid(buffer, size, pointer, offset)
    _require(security.IsValidSid(pointer), "peer_token_sid_invalid")
    count = c.string_at(pointer, 2)[1]
    return c.string_at(pointer, 8 + count * 4)


def _groups(security, token, kind):
    buffer, size = _token_information(security, token, kind, TokenGroups.groups.offset)
    count = w.DWORD.from_buffer(buffer).value
    end = TokenGroups.groups.offset + count * c.sizeof(SidAndAttributes)
    if not 0 < count <= 4096 or end > size or kind == 28 and count != 1:
        raise LocalPipeError("peer_token_groups_invalid")
    result = []
    for index in range(count):
        group = SidAndAttributes.from_buffer(
            buffer, TokenGroups.groups.offset + index * c.sizeof(SidAndAttributes)
        )
        result.append((_sid(security, buffer, size, group.sid, end), group.attributes))
    return result


def _identity(kernel, process):
    security, token, owner = _security(), w.HANDLE(), _TokenOwner(kernel)
    try:
        opened = security.OpenProcessToken(process, 8, c.byref(token))  # TOKEN_QUERY only.
        owner._handle = token.value
        _require(opened and token.value, "peer_token_open_failed")

        def scalar(kind):
            # Fixed DWORD classes need no sizing probe. TokenElevation can return
            # ERROR_BAD_LENGTH, not INSUFFICIENT_BUFFER, for a zero-length query.
            value, size = w.DWORD(), w.DWORD()
            _require(
                security.GetTokenInformation(
                    token, kind, c.byref(value), c.sizeof(value), c.byref(size)
                ),
                "peer_token_scalar_query_failed",
            )
            if size.value != c.sizeof(value):
                raise LocalPipeError("peer_token_scalar_invalid")
            return value.value

        if scalar(8) != 1:  # Process primary token, never an identification impersonation token.
            raise LocalPipeError("peer_token_type_invalid")
        user_buffer, user_size = _token_information(security, token, 1, c.sizeof(SidAndAttributes))
        user = _sid(
            security,
            user_buffer,
            user_size,
            SidAndAttributes.from_buffer(user_buffer).sid,
            c.sizeof(SidAndAttributes),
        )
        logon, attributes = _groups(security, token, 28)[0]
        if (
            attributes & 0xC0000000 != 0xC0000000
            or len(logon) != 20
            or logon[:12] != b"\x01\x03\x00\x00\x00\x00\x00\x05\x05\x00\x00\x00"
        ):
            raise LocalPipeError("peer_token_logon_invalid")
        label, size = _token_information(security, token, 25, c.sizeof(SidAndAttributes))
        entry = SidAndAttributes.from_buffer(label)
        integrity = _sid(security, label, size, entry.sid, c.sizeof(SidAndAttributes))
        if (
            entry.attributes & 0x20 != 0x20
            or len(integrity) != 12
            or integrity[:8] != b"\x01\x01\x00\x00\x00\x00\x00\x10"
        ):
            raise LocalPipeError("peer_token_integrity_invalid")
        administrator = any(
            sid == _ADMINISTRATORS and flags & 4 and not flags & 16
            for sid, flags in _groups(security, token, 2)
        )
        return _Identity(
            user,
            logon,
            scalar(12),
            int.from_bytes(integrity[8:], "little"),
            bool(scalar(20)),
            bool(administrator),
            bool(scalar(29)),
        )
    except IsolationError as error:
        raise LocalPipeError("peer_token_query_failed") from error
    finally:
        owner._handle = token.value
        owner.close()


def _eligible(identity, requirement):
    if identity.app_container or identity.integrity < 0x2000:
        raise LocalPipeError("peer_token_policy_rejected")
    if requirement is PeerRequirement.ELEVATED_RECOVERY and (
        not identity.elevated or not identity.administrator or identity.integrity < 0x3000
    ):
        raise LocalPipeError("peer_recovery_elevation_required")


class TokenPinnedProcess(ProcessPin):
    """Pin a known process and recheck its primary token on every OS peer-PID check."""

    def __init__(self, process_handle, *, requirement=PeerRequirement.PROBE):
        if not isinstance(requirement, PeerRequirement):
            raise ValueError("invalid_pipe_peer_requirement")
        if type(process_handle) is not int or not process_handle:
            raise ValueError("invalid_pipe_process_handle")
        kernel = _api()
        self._baseline = _identity(kernel, kernel.GetCurrentProcess())
        self._requirement = requirement
        _eligible(self._baseline, requirement)
        super().__init__(process_handle)

    def verify(self, peer_pid):
        super().verify(peer_pid)
        local = _identity(self._kernel, self._kernel.GetCurrentProcess())
        _eligible(local, self._requirement)
        if local != self._baseline:
            raise LocalPipeError("peer_local_identity_changed")
        identity = _identity(self._kernel, self._handle)
        _eligible(identity, self._requirement)
        if identity != self._baseline:
            raise LocalPipeError("peer_token_identity_mismatch")
        # Reject exit/closed-handle/replaced-process races during the token query.
        super().verify(peer_pid)


def _protection_role(identity, role):
    if role is ProtectionRole.HELPER:
        _eligible(identity, PeerRequirement.ELEVATED_RECOVERY)
        if identity.integrity != 0x3000:
            raise LocalPipeError("protection_helper_token_rejected")
    elif (
        identity.app_container
        or identity.integrity != 0x2000
        or identity.elevated
        or identity.administrator
    ):
        raise LocalPipeError("protection_gui_must_be_unelevated")


class ProtectionPeer(ProcessPin):
    """Same interactive identity, opposite privilege roles; not code authentication.

    The GUI pins the handle returned by its approved UAC launch. The helper pins
    the connecting GUI separately. A different administrator's credentials are
    deliberately unsupported. Runtime/source validation is a separate boundary.
    """

    def __init__(self, process_handle, *, local_role):
        if not isinstance(local_role, ProtectionRole):
            raise ValueError("invalid_protection_role")
        if type(process_handle) is not int or not process_handle:
            raise ValueError("invalid_pipe_process_handle")
        kernel = _api()
        self._local_role = local_role
        self._remote_role = (
            ProtectionRole.HELPER if local_role is ProtectionRole.GUI else ProtectionRole.GUI
        )
        self._local = _identity(kernel, kernel.GetCurrentProcess())
        _protection_role(self._local, self._local_role)
        self._remote = None
        super().__init__(process_handle)

    def verify(self, peer_pid):
        super().verify(peer_pid)
        local = _identity(self._kernel, self._kernel.GetCurrentProcess())
        if local != self._local:
            raise LocalPipeError("protection_local_identity_changed")
        _protection_role(local, self._local_role)
        remote = _identity(self._kernel, self._handle)
        _protection_role(remote, self._remote_role)
        if (remote.user, remote.logon, remote.session) != (local.user, local.logon, local.session):
            raise LocalPipeError("protection_interactive_identity_mismatch")
        if self._remote is not None and remote != self._remote:
            raise LocalPipeError("protection_peer_identity_changed")
        super().verify(peer_pid)
        self._remote = remote
