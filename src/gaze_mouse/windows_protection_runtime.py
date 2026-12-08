"""Read-only protected-runtime lease. No installation, ACL changes, or elevation.

Trust begins at the OS Program Files directory with a protected DACL. Pin the
namespace above it too, but do not mistake a writable volume root for inherited
write access inside that boundary. This is not signature verification or protection
against administrators, kernel compromise, bootloader injection, or disk rollback.
"""

import ctypes as c
import json
import sys
from ctypes import wintypes as w
from enum import Enum
from pathlib import Path
from uuid import UUID

from .windows_policy_types import Guid

HELPER_NAME = "GazeMouse-Protection.exe"
_PROGRAM_FILES = UUID("905e63b6-c1bf-494e-b29c-65b732d3d21a")
_INVALID = c.c_void_p(-1).value
_retained = set()


class ProtectionRuntimeError(RuntimeError):
    pass


class _PathRole(Enum):
    VOLUME_ROOT = 1
    PROGRAM_FILES = 2
    ANCESTOR = 3
    PAYLOAD = 4


def _sid_bytes(*parts):
    return (
        bytes((1, len(parts)))
        + b"\0\0\0\0\0\x05"
        + b"".join(part.to_bytes(4, "little") for part in parts)
    )


_TRUSTED_OWNERS = frozenset(
    (
        _sid_bytes(18),
        _sid_bytes(32, 544),
        _sid_bytes(80, 956008885, 3418522649, 1831038044, 1853292631, 2271478464),
    )
)


def _validate_acl(owner, entries, *, role=_PathRole.PAYLOAD):
    if not isinstance(role, _PathRole):
        raise ValueError("invalid_protection_path_role")
    if owner not in _TRUSTED_OWNERS or type(entries) is not tuple or len(entries) > 4096:
        raise ProtectionRuntimeError("protection_runtime_owner_rejected")
    # Generic all/write, maximum allowed, security/owner/delete, file/dir mutations.
    mutations = (
        0
        if role is _PathRole.VOLUME_ROOT
        else 0x520D0000 | (0x156 if role is _PathRole.PAYLOAD else 0x40)
    )
    for kind, flags, mask, sid in entries:
        if kind not in (0, 1) or flags & ~0x1F:
            raise ProtectionRuntimeError("protection_runtime_ace_unsupported")
        if kind == 0 and not flags & 8 and sid not in _TRUSTED_OWNERS and mask & mutations:
            raise ProtectionRuntimeError("protection_runtime_writable")


class _Information(c.Structure):
    _fields_ = [
        ("attributes", w.DWORD),
        ("creation", w.FILETIME),
        ("access", w.FILETIME),
        ("write", w.FILETIME),
        ("volume", w.DWORD),
        ("size_high", w.DWORD),
        ("size_low", w.DWORD),
        ("links", w.DWORD),
        ("index_high", w.DWORD),
        ("index_low", w.DWORD),
    ]


class _AclSize(c.Structure):
    _fields_ = [("count", w.DWORD), ("used", w.DWORD), ("free", w.DWORD)]


class _AceHeader(c.Structure):
    _fields_ = [("kind", c.c_ubyte), ("flags", c.c_ubyte), ("size", c.c_uint16)]


def _bind():
    if sys.platform != "win32":
        raise ProtectionRuntimeError("protection_requires_windows")
    kernel = c.WinDLL("kernel32", use_last_error=True)
    security = c.WinDLL("advapi32", use_last_error=True)
    for library, name, result, arguments in (
        (
            kernel,
            "CreateFileW",
            w.HANDLE,
            [w.LPCWSTR, w.DWORD, w.DWORD, c.c_void_p, w.DWORD, w.DWORD, w.HANDLE],
        ),
        (kernel, "GetFileInformationByHandle", w.BOOL, [w.HANDLE, c.POINTER(_Information)]),
        (kernel, "CloseHandle", w.BOOL, [w.HANDLE]),
        (kernel, "LocalFree", c.c_void_p, [c.c_void_p]),
        (
            security,
            "GetSecurityInfo",
            w.DWORD,
            [w.HANDLE, c.c_int, w.DWORD] + [c.POINTER(c.c_void_p)] * 5,
        ),
        (
            security,
            "GetSecurityDescriptorControl",
            w.BOOL,
            [c.c_void_p, c.POINTER(w.WORD), c.POINTER(w.DWORD)],
        ),
        (security, "GetAclInformation", w.BOOL, [c.c_void_p, c.c_void_p, w.DWORD, c.c_int]),
        (security, "GetAce", w.BOOL, [c.c_void_p, w.DWORD, c.POINTER(c.c_void_p)]),
        (security, "IsValidSid", w.BOOL, [c.c_void_p]),
    ):
        function = getattr(library, name)
        function.restype, function.argtypes = result, arguments
    return kernel, security


def _known_folder(identifier):
    if sys.platform != "win32" or c.sizeof(c.c_void_p) != 8:
        raise ProtectionRuntimeError("protection_requires_64bit_windows")
    shell, ole = c.WinDLL("shell32"), c.WinDLL("ole32")
    shell.SHGetKnownFolderPath.argtypes = [
        c.POINTER(Guid),
        w.DWORD,
        w.HANDLE,
        c.POINTER(c.c_void_p),
    ]
    shell.SHGetKnownFolderPath.restype = c.c_long
    ole.CoTaskMemFree.argtypes, ole.CoTaskMemFree.restype = [c.c_void_p], None
    result, folder = c.c_void_p(), Guid.from_uuid(identifier)
    try:
        if (
            shell.SHGetKnownFolderPath(c.byref(folder), 0, None, c.byref(result)) != 0
            or not result.value
        ):
            raise ProtectionRuntimeError("protection_program_files_query_failed")
        directory = Path(c.wstring_at(result))
        if not directory.is_absolute() or directory.anchor.startswith("\\\\"):
            raise ProtectionRuntimeError("protection_program_files_rejected")
        return directory
    finally:
        if result.value:
            ole.CoTaskMemFree(result)


def protection_directory():
    """Fixed OS-known Program Files path, never registry/HOME/environment/CLI input."""
    return _known_folder(_PROGRAM_FILES) / "GazeMouse" / "Protection"


class ProtectedRuntime:
    """Pin the entire fixed, already-installed runtime; never repairs permissions."""

    def __init__(self):
        self.directory = protection_directory()
        self.executable = self.directory / HELPER_NAME
        self.state_directory = self.directory.parent / "CameraState"
        self._kernel, self._security = _bind()
        self._handles = []
        self._opened = False

    def _sid(self, pointer, *, maximum=68):
        if not pointer:
            raise ProtectionRuntimeError("protection_runtime_sid_invalid")
        prefix = c.string_at(pointer, 2)
        size = 8 + prefix[1] * 4
        if prefix[0] != 1 or not 0 < prefix[1] <= 15 or size > maximum:
            raise ProtectionRuntimeError("protection_runtime_sid_invalid")
        if not self._security.IsValidSid(pointer):
            raise ProtectionRuntimeError("protection_runtime_sid_invalid")
        return c.string_at(pointer, size)

    def _security_check(self, handle, *, role):
        owner, dacl, descriptor = c.c_void_p(), c.c_void_p(), c.c_void_p()
        try:
            status = self._security.GetSecurityInfo(
                handle, 1, 1 | 4, c.byref(owner), None, c.byref(dacl), None, c.byref(descriptor)
            )
            if status or not descriptor.value or not dacl.value:
                raise ProtectionRuntimeError("protection_runtime_security_query_failed")
            if role is _PathRole.PROGRAM_FILES:
                control, revision = w.WORD(), w.DWORD()
                if (
                    not self._security.GetSecurityDescriptorControl(
                        descriptor, c.byref(control), c.byref(revision)
                    )
                    or revision.value != 1
                ):
                    raise ProtectionRuntimeError("protection_runtime_control_query_failed")
                # A writable root cannot propagate ACEs through this boundary.
                if control.value & 0x1004 != 0x1004:  # DACL_PRESENT | DACL_PROTECTED
                    raise ProtectionRuntimeError("protection_program_files_inheritance_enabled")
            size = _AclSize()
            if not self._security.GetAclInformation(dacl, c.byref(size), c.sizeof(size), 2):
                raise ProtectionRuntimeError("protection_runtime_acl_query_failed")
            if size.count > 4096 or not 8 <= size.used <= 65535:
                raise ProtectionRuntimeError("protection_runtime_acl_invalid")
            start, entries = dacl.value, []
            for index in range(size.count):
                ace = c.c_void_p()
                if not self._security.GetAce(dacl, index, c.byref(ace)) or not ace.value:
                    raise ProtectionRuntimeError("protection_runtime_ace_query_failed")
                if not start + 8 <= ace.value <= start + size.used - 4:
                    raise ProtectionRuntimeError("protection_runtime_ace_invalid")
                header = _AceHeader.from_address(ace.value)
                if (
                    header.kind not in (0, 1)
                    or header.size < 20
                    or ace.value + header.size > start + size.used
                ):
                    raise ProtectionRuntimeError("protection_runtime_ace_unsupported")
                mask = w.DWORD.from_address(ace.value + 4).value
                sid = self._sid(ace.value + 8, maximum=header.size - 8)
                entries.append((header.kind, header.flags, mask, sid))
            _validate_acl(self._sid(owner), tuple(entries), role=role)
        finally:
            if descriptor.value and self._kernel.LocalFree(descriptor):
                self._pending_descriptor = descriptor
                _retained.add(self)
                raise ProtectionRuntimeError("protection_runtime_descriptor_free_failed")

    def _pin(self, path, *, directory, role=_PathRole.PAYLOAD):
        if not isinstance(role, _PathRole):
            raise ValueError("invalid_protection_path_role")
        if role is _PathRole.VOLUME_ROOT and (not directory or path != Path(path.anchor)):
            raise ProtectionRuntimeError("protection_volume_root_path_rejected")
        # READ_CONTROL | FILE_READ_ATTRIBUTES; no execution, writes, or inheritance.
        handle = self._kernel.CreateFileW(str(path), 0x20080, 1, None, 3, 0x2200000, None)
        if not handle or handle == _INVALID:
            raise ProtectionRuntimeError("protection_runtime_open_failed")
        self._handles.append(handle)
        info = _Information()
        if not self._kernel.GetFileInformationByHandle(handle, c.byref(info)):
            raise ProtectionRuntimeError("protection_runtime_information_failed")
        if info.attributes & 0x400 or bool(info.attributes & 0x10) != directory:
            raise ProtectionRuntimeError("protection_runtime_reparse_or_type_rejected")
        if not directory and info.links != 1:
            raise ProtectionRuntimeError("protection_runtime_hardlink_rejected")
        self._security_check(handle, role=role)

    def open(self):
        if self._opened or self._handles:
            raise ProtectionRuntimeError("protection_runtime_not_reusable")
        try:
            # Pin the namespace first; protected Program Files must then establish
            # an inheritance boundary before any runtime file is accepted.
            program_files = self.directory.parent.parent
            for path in reversed(self.directory.parents):
                role = (
                    _PathRole.PROGRAM_FILES
                    if path == program_files
                    else _PathRole.VOLUME_ROOT
                    if path == Path(path.anchor)
                    else _PathRole.ANCESTOR
                )
                self._pin(path, directory=True, role=role)
            self._pin(self.directory, directory=True)
            self._pin(self.state_directory, directory=True)
            pending, files = [self.directory], 0
            while pending:
                current = pending.pop()
                for path in current.iterdir():
                    files += 1
                    if files > 10000:
                        raise ProtectionRuntimeError("protection_runtime_oversize")
                    is_directory = path.is_dir()
                    self._pin(path, directory=is_directory)
                    if is_directory:
                        pending.append(path)
            if not self.executable.is_file():
                raise ProtectionRuntimeError("protection_executable_missing")
            self._opened = True
            return self
        except BaseException:
            self.close()
            raise

    def supports_camera_preview(self) -> bool:
        """Optional capability only, read after pinning; never a privacy/trust verdict."""
        if not self._opened:
            raise ProtectionRuntimeError("protection_runtime_not_open")
        path = self.directory / "PROTECTION-BUILD.json"
        if not path.is_file():
            return False  # Older protected installations expose numeric observations only.
        if path.stat().st_size > 1024 * 1024:
            raise ProtectionRuntimeError("protection_manifest_oversize")

        def unique(pairs):
            value = dict(pairs)
            if len(value) != len(pairs):
                raise ValueError("duplicate_protection_manifest_field")
            return value

        try:
            metadata = json.loads(path.read_bytes(), object_pairs_hook=unique)
            protocol = metadata.get("camera_preview_protocol", 0)
            if type(protocol) is not int or protocol not in (0, 1):
                raise ValueError("unsupported_preview_protocol")
            return protocol == 1
        except (ValueError, TypeError, AttributeError, RecursionError) as error:
            raise ProtectionRuntimeError("protection_manifest_invalid") from error

    def close(self):
        self._opened = False
        if hasattr(self, "_pending_descriptor"):
            if self._kernel.LocalFree(self._pending_descriptor):
                raise ProtectionRuntimeError("protection_runtime_descriptor_free_failed")
            del self._pending_descriptor
        while self._handles:
            if not self._kernel.CloseHandle(self._handles[-1]):
                _retained.add(self)
                raise ProtectionRuntimeError("protection_runtime_close_failed")
            self._handles.pop()
        _retained.discard(self)

    def __enter__(self):
        return self.open()

    def __exit__(self, *args):
        self.close()
