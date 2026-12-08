"""Dedicated elevated camera host. No services, drivers, autorun or general commands."""

import argparse
import ctypes as c
import os
import sys
import threading
from ctypes import wintypes as w
from pathlib import Path
from uuid import UUID

from .camera_protection import ProtectionOwner, serve
from .camera_session import CleanupPendingError
from .windows_camera_policy import NATIVE_POLICY_ACTIVATION_BLOCK
from .windows_local_pipe import CAMERA_PREVIEW_MESSAGE_LIMIT, LocalPipe, _api, _endpoint
from .windows_peer_identity import ProtectionPeer, ProtectionRole
from .windows_protection_runtime import ProtectedRuntime, _known_folder

# User-requested experimental activation, not trusted-bootstrap/recovery certification.
PROTECTION_HOST_ACTIVATION_BLOCK = ""
_retained_hosts = []


def _confirm_cleanup_retry() -> bool:
    """Local interactive choice only; no request data or saved identity supplies consent."""
    user = c.WinDLL("user32", use_last_error=True)
    user.MessageBoxW.argtypes = [w.HWND, w.LPCWSTR, w.LPCWSTR, w.UINT]
    user.MessageBoxW.restype = c.c_int
    result = user.MessageBoxW(
        None,
        "앱 연결이 종료됐으며 카메라 중단·격리 정리의 완료를 확인하지 못했습니다.\n\n"
        "다시 시도: 이 도우미가 보관한 자원만 정리합니다. 촬영을 재개하지 않습니다.\n\n"
        "취소: 도우미와 정리 기록을 보존합니다. 프로필·권한·규칙을 임의로 삭제하지 마세요.",
        "Gaze Mouse · 격리 정리 확인",
        0x5 | 0x30 | 0x100,  # MB_RETRYCANCEL | MB_ICONWARNING | MB_DEFBUTTON2.
    )
    if result not in (2, 4):  # IDCANCEL / IDRETRY; failed or unknown UI is not consent.
        raise RuntimeError("protection_cleanup_confirmation_failed")
    return result == 4


def _retry_retained_cleanup(owner):
    while not owner.cleanup_complete:
        if not _confirm_cleanup_retry():
            return
        try:
            owner.retry_cleanup()
        except CleanupPendingError:
            pass  # Another attempt needs a fresh explicit choice, never a timer.


def _fixed_environment(runtime):
    """Discard ambient secrets/injection settings before constructing a worker.

    This cannot authenticate the frozen bootloader's earlier environment handling;
    that separate review is one reason the helper activation gate remains closed.
    """
    kernel = _api()
    kernel.GetWindowsDirectoryW.argtypes, kernel.GetWindowsDirectoryW.restype = (
        [w.LPWSTR, w.UINT],
        w.UINT,
    )
    buffer = c.create_unicode_buffer(32768)
    count = kernel.GetWindowsDirectoryW(buffer, len(buffer))
    if not 0 < count < len(buffer) or not Path(buffer.value).is_absolute():
        raise RuntimeError("protection_windows_directory_failed")
    system = Path(buffer.value)
    temporary = runtime.state_directory / "temp"
    temporary.mkdir(exist_ok=True)
    if temporary.is_symlink() or temporary.is_junction():
        raise RuntimeError("protection_temporary_directory_rejected")
    runtime._pin(temporary, directory=True)
    result = {
        "SystemRoot": str(system),
        "WINDIR": str(system),
        "PATH": os.pathsep.join(map(str, (system / "System32", system))),
        "TEMP": str(temporary),
        "TMP": str(temporary),
        "PYTHONNOUSERSITE": "1",
        "PYTHONUTF8": "1",
        "PYINSTALLER_RESET_ENVIRONMENT": "1",
    }
    for name, identifier in (
        ("USERPROFILE", "5e6c858f-0e22-4760-9afe-ea3317b67173"),
        ("LOCALAPPDATA", "f1b32785-6fba-4fcf-9d55-7b8e7f157091"),
        ("APPDATA", "3eb685db-65f9-4cf6-a03a-e3ef65729f3d"),
    ):
        result[name] = str(_known_folder(UUID(identifier)))
    return result


def require_activation():
    if PROTECTION_HOST_ACTIVATION_BLOCK or NATIVE_POLICY_ACTIVATION_BLOCK:
        raise RuntimeError("protection_host_activation_blocked")
    from .tracking import CAMERA_PRIVACY_BLOCK

    if CAMERA_PRIVACY_BLOCK:
        raise RuntimeError("protection_host_activation_blocked")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Gaze Mouse camera protection host")
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--gui-pid", required=True, type=int)
    parser.add_argument("--session", required=True)
    args = parser.parse_args(argv)
    # Consent cannot clear any of the release/privilege/source authentication gates.
    require_activation()
    _endpoint(args.endpoint)
    if not 0 < args.gui_pid < 2**32 or not getattr(sys, "frozen", False):
        raise ValueError("invalid_protection_host_invocation")
    from .protection_protocol import ProtectionCommand, ProtectionRequest

    ProtectionRequest(args.session, 0, ProtectionCommand.START, 0)
    runtime, peer, connection, owner = ProtectedRuntime(), None, None, None
    kernel = _api()
    kernel.OpenProcess.argtypes, kernel.OpenProcess.restype = [w.DWORD, w.BOOL, w.DWORD], w.HANDLE
    handle = None
    try:
        runtime.open()
        if Path(sys.executable) != runtime.executable:
            raise RuntimeError("protection_host_image_path_rejected")
        environment = _fixed_environment(runtime)
        os.environ.clear()
        os.environ.update(environment)
        handle = kernel.OpenProcess(0x101000, False, args.gui_pid)
        if not handle:
            raise RuntimeError("protection_gui_process_unavailable")
        peer = ProtectionPeer(handle, local_role=ProtectionRole.HELPER)
        if not kernel.CloseHandle(handle):
            raise RuntimeError("protection_gui_handle_close_failed")
        handle = None
        connection = LocalPipe.connect(
            args.endpoint, peer, message_limit=CAMERA_PREVIEW_MESSAGE_LIMIT
        )
        owner = ProtectionOwner(runtime, args.session)
        serve(connection, peer, owner)
        return 0
    finally:
        if owner is not None and not owner.cleanup_complete:
            try:
                _retry_retained_cleanup(owner)
            finally:
                if not owner.cleanup_complete:
                    # Cancel, UI failure or unrecoverable cleanup retains the exact
                    # live owner and leases, without reconstructing saved authority.
                    _retained_hosts.append((runtime, peer, connection, owner, handle))
                    threading.Event().wait()
        if connection is not None:
            connection.close()
        if peer is not None:
            peer.close()
        if handle is not None and not kernel.CloseHandle(handle):
            _retained_hosts.append((runtime, peer, connection, owner, handle))
            raise RuntimeError("protection_gui_handle_close_failed")
        runtime.close()
