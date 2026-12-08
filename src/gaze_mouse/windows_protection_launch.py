"""Explicit, camera-scoped UAC launch of the fixed protected helper only.

Not called by diagnostics, installers, or Jev. No trusted-process claim is made
from a PID or path string alone; native peer/runtime checks are still required.
"""

import ctypes as c
import os
import subprocess
from ctypes import wintypes as w

from .protection_host import require_activation
from .protection_protocol import ProtectionCommand, ProtectionRequest
from .windows_local_pipe import CAMERA_PREVIEW_MESSAGE_LIMIT, LocalPipe, _api, new_endpoint
from .windows_peer_identity import ProtectionPeer, ProtectionRole, _identity, _protection_role
from .windows_protection_runtime import ProtectedRuntime, ProtectionRuntimeError

_retained_launches = set()


class _ExecuteInfo(c.Structure):
    _fields_ = [
        ("size", w.DWORD),
        ("mask", c.c_ulong),
        ("window", w.HWND),
        ("verb", w.LPCWSTR),
        ("file", w.LPCWSTR),
        ("parameters", w.LPCWSTR),
        ("directory", w.LPCWSTR),
        ("show", c.c_int),
        ("instance", w.HINSTANCE),
        ("id_list", c.c_void_p),
        ("class_name", w.LPCWSTR),
        ("class_key", w.HKEY),
        ("hotkey", w.DWORD),
        ("icon_or_monitor", w.HANDLE),
        ("process", w.HANDLE),
    ]


class ProtectionLaunch:
    """One helper handle, one pipe, one pinned runtime. Consent is never persisted."""

    def __init__(self):
        self.runtime = None
        self.peer = self.connection = self._handle = None
        self._kernel = None
        self._used = False
        self.preview_available = False

    def start(self, session_id, *, elevation_consent=False):
        if type(elevation_consent) is not bool or not elevation_consent:
            raise ValueError("protection_elevation_consent_required")
        if self._used:
            raise RuntimeError("protection_launch_not_reusable")
        # Validate all externally supplied data before loading APIs or showing UAC.
        ProtectionRequest(session_id, 0, ProtectionCommand.START, 0)
        require_activation()
        self._used = True
        self._kernel = _api()
        _protection_role(
            _identity(self._kernel, self._kernel.GetCurrentProcess()), ProtectionRole.GUI
        )
        self.runtime = ProtectedRuntime()
        _retained_launches.add(self)
        try:
            self.runtime.open()
            self.preview_available = self.runtime.supports_camera_preview()
            self.endpoint = new_endpoint()
            self.connection = LocalPipe.listen(
                self.endpoint, message_limit=CAMERA_PREVIEW_MESSAGE_LIMIT
            )
            shell = c.WinDLL("shell32", use_last_error=True)
            shell.ShellExecuteExW.restype = w.BOOL
            shell.ShellExecuteExW.argtypes = [c.POINTER(_ExecuteInfo)]
            arguments = [
                "--endpoint",
                self.endpoint,
                "--gui-pid",
                str(os.getpid()),
                "--session",
                session_id,
            ]
            info = _ExecuteInfo(
                size=c.sizeof(_ExecuteInfo),
                mask=0x40 | 0x100,
                verb="runas",
                file=str(self.runtime.executable),
                parameters=subprocess.list2cmdline(arguments),
                directory=str(self.runtime.directory),
                show=0,
            )
            launched = shell.ShellExecuteExW(c.byref(info))
            self._handle = info.process
            if not launched or not self._handle:
                raise ProtectionRuntimeError("protection_uac_cancelled_or_failed")
            self._verify_image()
            self.peer = ProtectionPeer(self._handle, local_role=ProtectionRole.GUI)
            self.connection.accept(self.peer, timeout=30)
            self._verify_image()
            return self
        except BaseException:
            self.close()
            raise

    def _verify_image(self):
        query = self._kernel.QueryFullProcessImageNameW
        query.restype, query.argtypes = w.BOOL, [w.HANDLE, w.DWORD, w.LPWSTR, c.POINTER(w.DWORD)]
        buffer, size = c.create_unicode_buffer(32768), w.DWORD(32768)
        if not query(self._handle, 0, buffer, c.byref(size)) or (
            buffer.value.casefold() != str(self.runtime.executable).casefold()
        ):
            raise ProtectionRuntimeError("protection_helper_image_mismatch")

    def close(self):
        if self.connection is not None:
            self.connection.close()
            self.connection = None
        if self._handle is not None:
            # The disconnected helper has a bounded receive deadline and cleans
            # its own worker. Never terminate it to make cleanup appear successful.
            if self._kernel.WaitForSingleObject(self._handle, 10000) != 0:
                _retained_launches.add(self)
                raise ProtectionRuntimeError("protection_helper_stop_pending")
        if self.peer is not None:
            self.peer.close()
            self.peer = None
        if self._handle is not None:
            if not self._kernel.CloseHandle(self._handle):
                _retained_launches.add(self)
                raise ProtectionRuntimeError("protection_helper_handle_close_failed")
            self._handle = None
        if self.runtime is not None:
            self.runtime.close()
        _retained_launches.discard(self)
