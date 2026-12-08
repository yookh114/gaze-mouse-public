"""Read-only observations for one validated trial identity, never cleanup authority."""

import ctypes as c
import sys
from pathlib import Path

from .isolation_state import PROFILE_PATTERN, SID_PATTERN

MAPPINGS_KEY = (
    r"Software\Classes\Local Settings\Software\Microsoft\Windows"
    r"\CurrentVersion\AppContainer\Mappings"
)


class _AclSize(c.Structure):
    _fields_ = [("count", c.c_uint32), ("used", c.c_uint32), ("free", c.c_uint32)]


class _AceHeader(c.Structure):
    _fields_ = [("kind", c.c_ubyte), ("flags", c.c_ubyte), ("size", c.c_uint16)]


class WindowsResidueInspector:
    def __init__(self, packages: Path):
        if sys.platform != "win32":
            raise OSError("Windows residue inspection requires Windows")
        self.packages = packages
        self.userenv = c.WinDLL("userenv", use_last_error=True)
        self.security = c.WinDLL("advapi32", use_last_error=True)
        self.kernel = c.WinDLL("kernel32", use_last_error=True)
        for library, name, result, arguments in (
            (
                self.userenv,
                "DeriveAppContainerSidFromAppContainerName",
                c.c_long,
                [c.c_wchar_p, c.POINTER(c.c_void_p)],
            ),
            (
                self.security,
                "ConvertSidToStringSidW",
                c.c_int,
                [c.c_void_p, c.POINTER(c.c_wchar_p)],
            ),
            (self.security, "FreeSid", c.c_void_p, [c.c_void_p]),
            (self.kernel, "LocalFree", c.c_void_p, [c.c_void_p]),
            (
                self.security,
                "GetNamedSecurityInfoW",
                c.c_uint32,
                [
                    c.c_wchar_p,
                    c.c_int,
                    c.c_uint32,
                    c.c_void_p,
                    c.c_void_p,
                    c.POINTER(c.c_void_p),
                    c.c_void_p,
                    c.POINTER(c.c_void_p),
                ],
            ),
            (
                self.security,
                "GetAclInformation",
                c.c_int,
                [c.c_void_p, c.c_void_p, c.c_uint32, c.c_int],
            ),
            (self.security, "GetAce", c.c_int, [c.c_void_p, c.c_uint32, c.POINTER(c.c_void_p)]),
            (self.security, "IsValidSid", c.c_int, [c.c_void_p]),
            (self.security, "EqualSid", c.c_int, [c.c_void_p, c.c_void_p]),
        ):
            function = getattr(library, name)
            function.restype, function.argtypes = result, arguments

    def _sid_text(self, sid) -> str:
        value = c.c_wchar_p()
        if not self.security.ConvertSidToStringSidW(sid, c.byref(value)):
            raise OSError(c.get_last_error(), "inspect_sid_text")
        try:
            return value.value
        finally:
            self.kernel.LocalFree(c.cast(value, c.c_void_p))

    def _mapping(self, sid: str, name: str) -> str:
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, MAPPINGS_KEY + "\\" + sid, 0, winreg.KEY_READ
            ) as key:
                moniker, kind = winreg.QueryValueEx(key, "Moniker")
        except FileNotFoundError:
            return "absent"
        except OSError:
            return "unreadable"
        return (
            "matching"
            if kind == winreg.REG_SZ
            and isinstance(moniker, str)
            and moniker.casefold() == name.casefold()
            else "mismatch"
        )

    def _storage(self, name: str) -> str:
        path = self.packages / name
        try:
            path.lstat()
            if path.is_symlink() or path.is_junction():
                return "linked"
            return "present"
        except FileNotFoundError:
            return "absent"
        except OSError:
            return "unreadable"

    def _acl(self, directory: Path, sid) -> dict:
        dacl, descriptor = c.c_void_p(), c.c_void_p()
        result = self.security.GetNamedSecurityInfoW(
            str(directory), 1, 4, None, None, c.byref(dacl), None, c.byref(descriptor)
        )
        try:
            if result:
                return {"state": "unreadable", "error_code": result}
            if not dacl.value:
                return {"state": "null_dacl"}
            size = _AclSize()
            if not self.security.GetAclInformation(dacl, c.byref(size), c.sizeof(size), 2):
                return {"state": "unreadable"}
            if size.count > 4096:
                return {"state": "oversize"}
            matches, inherited, unsupported = 0, 0, False
            for index in range(size.count):
                ace = c.c_void_p()
                if not self.security.GetAce(dacl, index, c.byref(ace)) or not ace.value:
                    return {"state": "unreadable"}
                header = c.cast(ace, c.POINTER(_AceHeader)).contents
                # Only basic allow/deny ACEs have the SID at this fixed offset.
                if header.kind not in (0, 1):
                    unsupported = True
                    continue
                if header.size < 16:
                    return {"state": "invalid"}
                ace_sid = ace.value + 8
                count = c.c_ubyte.from_address(ace_sid + 1).value
                if count > 15 or 16 + 4 * count > header.size:
                    return {"state": "invalid"}
                if not self.security.IsValidSid(ace_sid):
                    return {"state": "invalid"}
                if self.security.EqualSid(sid, ace_sid):
                    matches += 1
                    inherited += bool(header.flags & 0x10)
            return {
                "state": "matching_sid" if matches else "partial" if unsupported else "absent",
                "matching_aces": matches,
                "inherited_matching_aces": inherited,
                "unsupported_ace_present": unsupported,
            }
        finally:
            if descriptor.value:
                self.kernel.LocalFree(descriptor)

    def inspect(self, directory: Path, profile_name: str, recorded_sid: str | None) -> dict:
        if not PROFILE_PATTERN.fullmatch(profile_name):
            raise ValueError("invalid_probe_profile_name")
        if recorded_sid is not None and not SID_PATTERN.fullmatch(recorded_sid):
            raise ValueError("invalid_probe_sid")
        if not directory.name.startswith(("isolation-probe-", "loopback-evidence-")):
            raise ValueError("invalid_trial_directory")
        if directory.is_symlink() or directory.is_junction():
            return {"status": "unknown", "reason": "linked_trial"}
        sid = c.c_void_p()
        result = self.userenv.DeriveAppContainerSidFromAppContainerName(profile_name, c.byref(sid))
        if result < 0:
            return {"status": "unknown", "reason": "sid_derivation_failed"}
        try:
            text = self._sid_text(sid)
            if recorded_sid is not None and text != recorded_sid:
                return {"status": "unknown", "reason": "sid_mismatch"}
            mapping = self._mapping(text, profile_name)
            storage = self._storage(profile_name)
            acl = self._acl(directory, sid)
            if mapping == "matching" or storage == "present" or acl["state"] == "matching_sid":
                status = "residue_observed"
            elif mapping == storage == acl["state"] == "absent":
                status = "no_residue_observed"
            else:
                status = "unknown"
            return {"status": status, "mapping": mapping, "storage": storage, "trial_acl": acl}
        except OSError:
            return {"status": "unknown", "reason": "sid_read_failed"}
        finally:
            self.security.FreeSid(sid)
