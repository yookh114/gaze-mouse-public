"""Bounded local messages; not code authentication or recovery readiness.

No WFP engine, camera, network, process launch, Job mutation or impersonation.
Pins own duplicated handles to caller-supplied processes, not arbitrary PID lookups.
"""

import ctypes as c
import math
import re
import sys
import threading
import uuid
from ctypes import wintypes as w
from enum import Enum

from .windows_isolation import (
    IsolationError,
    TokenGroups,
    _security,
    _token_information,
    _validated_sid,
)

MAX_MESSAGE = 512
CAMERA_MESSAGE_LIMIT = 4096
CAMERA_PREVIEW_MESSAGE_LIMIT = 65536
_PREFIX = "\\\\.\\pipe\\GazeMouse-local-probe-"
_INVALID_HANDLE = c.c_void_p(-1).value
# A cancellation request is not completion. Keep pending native buffers alive even
# if the caller drops the exception; close() may release them only after completion.
_retained = set()


class LocalPipeError(RuntimeError):
    def __init__(self, reason, *, native_status=None):
        self.reason, self.native_status = reason, native_status
        super().__init__(reason)


class PipeCleanupPending(LocalPipeError):
    def __init__(self, owner):
        self.owner = owner
        super().__init__("pipe_cleanup_pending")


class _SecurityAttributes(c.Structure):
    _fields_ = [("size", w.DWORD), ("descriptor", c.c_void_p), ("inherit", w.BOOL)]


class _Overlapped(c.Structure):
    _fields_ = [
        ("internal", c.c_size_t),
        ("internal_high", c.c_size_t),
        ("offset", w.DWORD),
        ("offset_high", w.DWORD),
        ("event", w.HANDLE),
    ]


class _State(Enum):
    LISTENING = 1
    CONNECTED = 2
    VERIFIED = 3
    FAILED = 4
    CLOSED = 5


class PipeDirection(Enum):
    READ = 0x120081
    WRITE = 0x120102


def _require(result, reason):
    if not result:
        raise LocalPipeError(reason, native_status=c.get_last_error() or None)


def _api():
    if sys.platform != "win32":
        raise LocalPipeError("pipe_requires_windows")
    kernel = c.WinDLL("kernel32", use_last_error=True)
    pointer = c.POINTER
    for name, result, arguments in (
        ("GetCurrentProcess", w.HANDLE, []),
        ("GetProcessId", w.DWORD, [w.HANDLE]),
        ("GetProcessTimes", w.BOOL, [w.HANDLE] + [pointer(w.FILETIME)] * 4),
        (
            "DuplicateHandle",
            w.BOOL,
            [w.HANDLE, w.HANDLE, w.HANDLE, pointer(w.HANDLE), w.DWORD, w.BOOL, w.DWORD],
        ),
        (
            "CreateNamedPipeW",
            w.HANDLE,
            [
                w.LPCWSTR,
                w.DWORD,
                w.DWORD,
                w.DWORD,
                w.DWORD,
                w.DWORD,
                w.DWORD,
                pointer(_SecurityAttributes),
            ],
        ),
        (
            "CreateFileW",
            w.HANDLE,
            [w.LPCWSTR, w.DWORD, w.DWORD, c.c_void_p, w.DWORD, w.DWORD, w.HANDLE],
        ),
        ("ConnectNamedPipe", w.BOOL, [w.HANDLE, pointer(_Overlapped)]),
        (
            "SetNamedPipeHandleState",
            w.BOOL,
            [w.HANDLE, pointer(w.DWORD), pointer(w.DWORD), pointer(w.DWORD)],
        ),
        ("GetNamedPipeClientProcessId", w.BOOL, [w.HANDLE, pointer(w.DWORD)]),
        ("GetNamedPipeServerProcessId", w.BOOL, [w.HANDLE, pointer(w.DWORD)]),
        (
            "ReadFile",
            w.BOOL,
            [w.HANDLE, c.c_void_p, w.DWORD, pointer(w.DWORD), pointer(_Overlapped)],
        ),
        (
            "WriteFile",
            w.BOOL,
            [w.HANDLE, c.c_void_p, w.DWORD, pointer(w.DWORD), pointer(_Overlapped)],
        ),
        ("GetOverlappedResult", w.BOOL, [w.HANDLE, pointer(_Overlapped), pointer(w.DWORD), w.BOOL]),
        ("CancelIoEx", w.BOOL, [w.HANDLE, pointer(_Overlapped)]),
        ("CreateEventW", w.HANDLE, [c.c_void_p, w.BOOL, w.BOOL, w.LPCWSTR]),
        ("WaitForSingleObject", w.DWORD, [w.HANDLE, w.DWORD]),
        ("CloseHandle", w.BOOL, [w.HANDLE]),
        ("LocalFree", c.c_void_p, [c.c_void_p]),
    ):
        function = getattr(kernel, name)
        function.restype, function.argtypes = result, arguments
    return kernel


def _milliseconds(timeout):
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or not 0 < timeout <= 30:
        raise ValueError("invalid_pipe_timeout")
    return math.ceil(timeout * 1000)


def _endpoint(value):
    if (
        type(value) is not str
        or not value.startswith(_PREFIX)
        or not re.fullmatch("[0-9a-f]{32}", value[len(_PREFIX) :])
    ):
        raise ValueError("invalid_local_pipe_endpoint")
    return value


def new_endpoint():
    return _PREFIX + uuid.uuid4().hex


def _logon_sid(kernel):
    security = _security()
    convert = security.ConvertSidToStringSidW
    convert.argtypes, convert.restype = [c.c_void_p, c.POINTER(c.c_void_p)], w.BOOL
    token, text = w.HANDLE(), c.c_void_p()
    try:
        _require(
            security.OpenProcessToken(kernel.GetCurrentProcess(), 8, c.byref(token)),
            "pipe_token_open_failed",
        )
        _require(token.value, "pipe_token_open_failed")
        buffer, size = _token_information(security, token, 28, c.sizeof(TokenGroups))
        groups = TokenGroups.from_buffer(buffer)
        if groups.count != 1 or groups.groups[0].attributes & 0xC0000000 != 0xC0000000:
            raise LocalPipeError("pipe_logon_identity_invalid")
        sid = _validated_sid(buffer, size, groups.groups[0].sid, c.sizeof(TokenGroups))
        _require(security.IsValidSid(sid), "pipe_logon_identity_invalid")
        _require(convert(sid, c.byref(text)), "pipe_logon_identity_invalid")
        _require(text.value, "pipe_logon_identity_invalid")
        value = c.wstring_at(text)
        if not re.fullmatch(r"S-1-5-5-[0-9]{1,10}-[0-9]{1,10}", value) or any(
            int(item) >= 2**32 for item in value.split("-")[-2:]
        ):
            raise LocalPipeError("pipe_logon_identity_invalid")
        return value
    except IsolationError as error:
        raise LocalPipeError("pipe_logon_identity_query_failed") from error
    finally:
        try:
            if text.value:
                _require(not kernel.LocalFree(text), "pipe_identity_free_failed")
        finally:
            if token.value:
                _require(kernel.CloseHandle(token), "pipe_token_close_failed")


class ProcessPin:
    """Own a minimal duplicate of a known process handle; never claim code trust."""

    def __init__(self, process_handle):
        if type(process_handle) is not int or not process_handle:
            raise ValueError("invalid_pipe_process_handle")
        self._kernel, self._handle = _api(), None
        duplicate = w.HANDLE()
        current = self._kernel.GetCurrentProcess()
        try:
            copied = self._kernel.DuplicateHandle(
                current, process_handle, current, c.byref(duplicate), 0x101000, False, 0
            )
            self._handle = duplicate.value
            _require(copied, "pipe_process_pin_failed")
            _require(self._handle, "pipe_process_pin_failed")
            self.pid = self._kernel.GetProcessId(self._handle)
            _require(self.pid, "pipe_process_pin_failed")
            self._created = self._creation_time()
            self.verify(self.pid)
        except BaseException:
            self._handle = duplicate.value
            self.close()
            raise

    def _creation_time(self):
        times = [w.FILETIME() for _ in range(4)]
        _require(
            self._kernel.GetProcessTimes(self._handle, *(c.byref(t) for t in times)),
            "pipe_process_time_failed",
        )
        return times[0].dwLowDateTime | times[0].dwHighDateTime << 32

    def verify(self, peer_pid):
        if (
            type(peer_pid) is not int
            or self._handle is None
            or peer_pid != self.pid
            or (
                self._kernel.WaitForSingleObject(self._handle, 0) != 258
                or self._kernel.GetProcessId(self._handle) != self.pid
                or self._creation_time() != self._created
            )
        ):
            raise LocalPipeError("pipe_peer_mismatch")

    def close(self):
        if self._handle is not None:
            if not self._kernel.CloseHandle(self._handle):
                _retained.add(self)
                raise PipeCleanupPending(self)
            self._handle = None
            _retained.discard(self)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


class LocalPipe:
    """One operation per owned handle; close cancels without freeing active buffers."""

    def __init__(self, kernel, handle, state, *, message_limit=MAX_MESSAGE):
        if type(message_limit) is not int or message_limit not in (
            MAX_MESSAGE,
            CAMERA_MESSAGE_LIMIT,
            CAMERA_PREVIEW_MESSAGE_LIMIT,
        ):
            raise ValueError("invalid_pipe_message_limit")
        self._message_limit = message_limit
        self._kernel, self._handle, self._state = kernel, handle, state
        self._operation = None
        self._io_pending = False
        self._run_lock = threading.Lock()
        self._metadata_lock = threading.RLock()
        self._stopping = False
        self._direction = None

    @classmethod
    def listen(cls, endpoint, *, message_limit=MAX_MESSAGE):
        if type(message_limit) is not int or message_limit not in (
            MAX_MESSAGE,
            CAMERA_MESSAGE_LIMIT,
            CAMERA_PREVIEW_MESSAGE_LIMIT,
        ):
            raise ValueError("invalid_pipe_message_limit")
        endpoint = _endpoint(endpoint)
        kernel, security = _api(), _security()
        convert = security.ConvertStringSecurityDescriptorToSecurityDescriptorW
        convert.argtypes = [w.LPCWSTR, w.DWORD, c.POINTER(c.c_void_p), c.POINTER(w.DWORD)]
        convert.restype = w.BOOL
        descriptor = c.c_void_p()
        owner = None
        try:
            # Server needs pipe-instance creation rights; clients request only data/
            # attributes/synchronize. No Everyone, anonymous, other logon or full access.
            acl = f"D:P(A;;0x0012019f;;;{_logon_sid(kernel)})"
            _require(convert(acl, 1, c.byref(descriptor), None), "pipe_security_create_failed")
            _require(descriptor.value, "pipe_security_create_failed")
            attributes = _SecurityAttributes(c.sizeof(_SecurityAttributes), descriptor, False)
            handle = kernel.CreateNamedPipeW(
                endpoint,
                3 | 0x80000 | 0x40000000,
                4 | 2 | 8,
                1,
                message_limit + 1,
                message_limit + 1,
                1000,
                c.byref(attributes),
            )
            _require(handle and handle != _INVALID_HANDLE, "pipe_create_failed")
            owner = cls(kernel, handle, _State.LISTENING, message_limit=message_limit)
            return owner
        finally:
            if descriptor.value and kernel.LocalFree(descriptor):
                if owner is not None:
                    owner.close()
                raise LocalPipeError("pipe_security_free_failed")

    @classmethod
    def connect(cls, endpoint, expected_server, *, message_limit=MAX_MESSAGE):
        if type(message_limit) is not int or message_limit not in (
            MAX_MESSAGE,
            CAMERA_MESSAGE_LIMIT,
            CAMERA_PREVIEW_MESSAGE_LIMIT,
        ):
            raise ValueError("invalid_pipe_message_limit")
        endpoint = _endpoint(endpoint)
        if not isinstance(expected_server, ProcessPin):
            raise ValueError("invalid_pipe_peer_pin")
        kernel = _api()
        # Identification only: the server may inspect but not act as this client.
        handle = kernel.CreateFileW(
            endpoint, 0x120183, 0, None, 3, 0x40000000 | 0x100000 | 0x10000, None
        )
        _require(handle and handle != _INVALID_HANDLE, "pipe_connect_failed")
        owner = cls(kernel, handle, _State.CONNECTED, message_limit=message_limit)
        try:
            mode = w.DWORD(2)
            _require(
                kernel.SetNamedPipeHandleState(handle, c.byref(mode), None, None),
                "pipe_mode_failed",
            )
            owner._verify_peer(kernel.GetNamedPipeServerProcessId, expected_server)
            return owner
        except BaseException:
            owner.close()
            raise

    def _verify_peer(self, query, expected):
        with self._metadata_lock:
            if self._stopping or self._handle is None:
                raise LocalPipeError("pipe_stopped")
            peer = w.DWORD()
            _require(query(self._handle, c.byref(peer)), "pipe_peer_query_failed")
            expected.verify(peer.value)
            self._state = _State.VERIFIED

    def accept(self, expected_client, *, timeout=5):
        if not isinstance(expected_client, ProcessPin):
            raise ValueError("invalid_pipe_peer_pin")
        if self._state is not _State.LISTENING:
            raise LocalPipeError("pipe_not_listening")
        try:
            self._io("connect", None, timeout)
            self._verify_peer(self._kernel.GetNamedPipeClientProcessId, expected_client)
        except BaseException:
            self._state = _State.FAILED
            raise

    def read(self, *, timeout=5):
        self._require_verified("read")
        buffer = c.create_string_buffer(self._message_limit + 1)
        count = self._io("read", buffer, timeout)
        if not 0 < count <= self._message_limit:
            self._state = _State.FAILED
            raise LocalPipeError("pipe_message_invalid")
        return buffer.raw[:count]

    def write(self, message, *, timeout=5):
        self._require_verified("write")
        if type(message) is not bytes or not 0 < len(message) <= self._message_limit:
            raise ValueError("invalid_pipe_message")
        buffer = c.create_string_buffer(message, len(message))
        if self._io("write", buffer, timeout) != len(message):
            self._state = _State.FAILED
            raise LocalPipeError("pipe_write_incomplete")

    def _require_verified(self, kind=None):
        if self._stopping or self._state is not _State.VERIFIED or self._operation is not None:
            raise LocalPipeError("pipe_not_verified")
        if self._direction is not None and kind != self._direction.name.lower():
            raise LocalPipeError("pipe_wrong_direction")

    def duplicate(self, direction):
        """Own a noninherited directional copy of an already peer-verified pipe."""
        if not isinstance(direction, PipeDirection):
            raise ValueError("invalid_pipe_direction")
        if not self._run_lock.acquire(blocking=False):
            raise LocalPipeError("pipe_operation_pending")
        try:
            with self._metadata_lock:
                self._require_verified()
                duplicate = w.HANDLE()
                current = self._kernel.GetCurrentProcess()
                owner = LocalPipe(
                    self._kernel, None, _State.VERIFIED, message_limit=self._message_limit
                )
                try:
                    copied = self._kernel.DuplicateHandle(
                        current,
                        self._handle,
                        current,
                        c.byref(duplicate),
                        direction.value,
                        False,
                        0,
                    )
                    owner._handle = duplicate.value
                    _require(copied and duplicate.value, "pipe_duplicate_failed")
                    owner._direction = direction
                    return owner
                except BaseException:
                    owner._handle = duplicate.value
                    owner.close()
                    raise
        finally:
            self._run_lock.release()

    def _release_operation(self):
        if self._operation is not None:
            overlap, _ = self._operation
            if not self._kernel.CloseHandle(overlap.event):
                _retained.add(self)
                raise PipeCleanupPending(self)
            self._operation = None
            self._io_pending = False

    def _cancel(self):
        overlap, _ = self._operation
        # Always inspect completion, including CancelIoEx's not-found race.
        self._kernel.CancelIoEx(self._handle, c.byref(overlap))
        count = w.DWORD()
        self._kernel.WaitForSingleObject(overlap.event, 2000)
        completed = self._kernel.GetOverlappedResult(
            self._handle, c.byref(overlap), c.byref(count), False
        )
        if not completed and c.get_last_error() == 996:
            _retained.add(self)
            raise PipeCleanupPending(self)
        self._io_pending = False
        self._release_operation()

    def _io(self, kind, buffer, timeout):
        wait_ms = _milliseconds(timeout)
        if not self._run_lock.acquire(blocking=False):
            raise LocalPipeError("pipe_operation_pending")
        count = w.DWORD()
        try:
            # Stop and submission share a lock: cancellation cannot precede the
            # native request and miss it. The operation owns its event/buffer.
            with self._metadata_lock:
                if kind == "connect":
                    if self._stopping or self._state is not _State.LISTENING:
                        raise LocalPipeError("pipe_not_listening")
                else:
                    self._require_verified(kind)
                event = self._kernel.CreateEventW(None, True, False, None)
                _require(event, "pipe_event_create_failed")
                overlap = _Overlapped(event=event)
                self._operation = (overlap, buffer)
                self._io_pending = True  # Interrupted submission may still be pending.
                if kind == "connect":
                    success = self._kernel.ConnectNamedPipe(self._handle, c.byref(overlap))
                else:
                    function = self._kernel.ReadFile if kind == "read" else self._kernel.WriteFile
                    success = function(
                        self._handle, buffer, len(buffer), c.byref(count), c.byref(overlap)
                    )
                status = 0 if success else c.get_last_error()
                self._io_pending = not success and status == 997
            if kind == "connect" and status == 535:  # Client connected before accept().
                return 0
            if not success and status != 997:
                raise LocalPipeError("pipe_io_failed", native_status=status or None)
            if not success:
                waited = self._kernel.WaitForSingleObject(event, wait_ms)
                if waited != 0:
                    wait_status = c.get_last_error() if waited != 258 else None
                    with self._metadata_lock:
                        self._state = _State.FAILED
                        self._cancel()
                    raise LocalPipeError(
                        "pipe_io_timeout" if waited == 258 else "pipe_io_wait_failed",
                        native_status=wait_status or None,
                    )
            with self._metadata_lock:
                completed = self._kernel.GetOverlappedResult(
                    self._handle, c.byref(overlap), c.byref(count), False
                )
                status = 0 if completed else c.get_last_error()
                self._io_pending = not completed and status == 996
                if not completed:
                    raise LocalPipeError("pipe_io_failed", native_status=status or None)
                if self._stopping:
                    raise LocalPipeError("pipe_stopped")
            return count.value
        except BaseException:
            self._state = _State.FAILED
            raise
        finally:
            try:
                with self._metadata_lock:
                    if self not in _retained:
                        if self._io_pending:
                            self._cancel()
                        else:
                            self._release_operation()
            finally:
                self._run_lock.release()

    def request_stop(self):
        """Cancel an active request from another thread; its owner releases memory."""
        with self._metadata_lock:
            self._stopping = True
            if self._state is not _State.CLOSED:
                self._state = _State.FAILED
            if self._operation is not None and self._io_pending:
                overlap, _ = self._operation
                self._kernel.CancelIoEx(self._handle, c.byref(overlap))

    def close(self):
        self.request_stop()
        if not self._run_lock.acquire(timeout=2):
            _retained.add(self)
            raise PipeCleanupPending(self)
        try:
            with self._metadata_lock:
                if self._operation is not None:
                    if self._io_pending:
                        self._cancel()
                    else:
                        self._release_operation()
                if self._handle is not None:
                    if not self._kernel.CloseHandle(self._handle):
                        _retained.add(self)
                        raise PipeCleanupPending(self)
                    self._handle = None
                self._state = _State.CLOSED
                _retained.discard(self)
        finally:
            self._run_lock.release()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
