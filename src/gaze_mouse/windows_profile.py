"""Explicitly owned temporary AppContainer profiles; no reuse, ACLs or worker launch."""

import ctypes as c
import os
from contextlib import contextmanager
from ctypes import wintypes as w
from pathlib import Path

from .windows_isolation import DeviceAccess, device_capabilities


class WindowsProfile:
    def __init__(self):
        self.kernel = c.WinDLL("kernel32", use_last_error=True)
        self.security = c.WinDLL("advapi32", use_last_error=True)
        self.userenv = c.WinDLL("userenv", use_last_error=True)
        self.ole = c.WinDLL("ole32", use_last_error=True)
        self.profile_created = self.profile_removed = False
        self.retained_for_review = False
        self._used = self._active_profile = False
        self._created_name = None
        for library, name, result, arguments in (
            (
                self.userenv,
                "CreateAppContainerProfile",
                c.c_long,
                [w.LPCWSTR, w.LPCWSTR, w.LPCWSTR, c.c_void_p, w.DWORD, c.POINTER(c.c_void_p)],
            ),
            (self.userenv, "DeleteAppContainerProfile", c.c_long, [w.LPCWSTR]),
            (self.userenv, "GetAppContainerFolderPath", c.c_long, [w.LPCWSTR, c.POINTER(w.LPWSTR)]),
            (self.ole, "CoTaskMemFree", None, [c.c_void_p]),
            (self.security, "FreeSid", c.c_void_p, [c.c_void_p]),
            (self.security, "ConvertSidToStringSidW", w.BOOL, [c.c_void_p, c.POINTER(w.LPWSTR)]),
            (self.kernel, "LocalFree", c.c_void_p, [c.c_void_p]),
        ):
            function = getattr(library, name)
            function.restype, function.argtypes = result, arguments

    @contextmanager
    def profile(self, name, *, device: DeviceAccess = DeviceAccess.NONE):
        if self._used:
            raise RuntimeError("profile_owner_already_used")
        self._used = True
        self._active_profile = False
        self._created_name = None
        self.profile_created = self.profile_removed = False
        self.retained_for_review = False
        self.profile_name = name
        sid = c.c_void_p()
        with device_capabilities(
            device, self.kernel if device is DeviceAccess.WEBCAM else None
        ) as devices:
            result = self.userenv.CreateAppContainerProfile(
                name,
                name,
                "Gaze Mouse temporary isolation session",
                c.cast(devices, c.c_void_p) if devices is not None else None,
                len(devices) if devices is not None else 0,
                c.byref(sid),
            )
        if result < 0:
            # Failed creation grants no authority to reuse or delete an existing profile.
            raise OSError(result, "create_profile")
        self.profile_created = True
        self._created_name = name
        self._active_profile = True
        try:
            yield sid
        finally:
            self._active_profile = False
            self.security.FreeSid(sid)
            if not self.retained_for_review:
                self._remove_owned_profile()

    def _remove_owned_profile(self):
        if not self.profile_created or self._created_name is None:
            raise RuntimeError("profile_not_owned")
        if self.profile_removed:
            return
        result = self.userenv.DeleteAppContainerProfile(self._created_name)
        self.profile_removed = result >= 0
        if result < 0:
            raise OSError(result, "delete_profile")

    def remove_after_cleanup(self) -> None:
        """Remove only this active creation after the caller has stopped owned workers."""
        if not self._active_profile or not self.profile_created or self._created_name is None:
            raise RuntimeError("no_active_owned_profile")
        if self.retained_for_review:
            raise RuntimeError("profile_retained_for_review")
        self._remove_owned_profile()

    def retain_for_review(self):
        """Retain an owned profile while worker or policy cleanup is uncertain."""
        if not self.profile_created or self.profile_removed:
            raise RuntimeError("profile_not_owned")
        self.retained_for_review = True

    def allow_removal_after_cleanup(self):
        """Caller has verified worker/policy cleanup; allow owned-context removal."""
        if not self.profile_created or self.profile_removed or not self.retained_for_review:
            raise RuntimeError("profile_not_retained_and_owned")
        self.retained_for_review = False

    def sid_text(self, sid):
        value = w.LPWSTR()
        if not self.security.ConvertSidToStringSidW(sid, c.byref(value)):
            raise OSError(c.get_last_error(), "sid_text")
        try:
            return value.value
        finally:
            self.kernel.LocalFree(c.cast(value, c.c_void_p))

    def profile_folder(self, sid):
        value = w.LPWSTR()
        result = self.userenv.GetAppContainerFolderPath(self.sid_text(sid), c.byref(value))
        if result < 0:
            raise OSError(result, "profile_folder")
        try:
            return Path(value.value)
        finally:
            self.ole.CoTaskMemFree(c.cast(value, c.c_void_p))


def profile_environment(api, sid):
    profile = api.profile_folder(sid)
    expected = Path(os.environ["LOCALAPPDATA"]) / "Packages" / api.profile_name
    if not profile.resolve().is_relative_to(expected.resolve()):
        raise RuntimeError("unexpected_profile_path")
    temporary = next(
        (path for path in (profile / "Temp", profile / "AC/Temp") if path.is_dir()), None
    )
    if temporary is None:
        raise RuntimeError("profile_temp_missing")
    system = os.environ["SystemRoot"]
    return temporary, {
        "SystemRoot": system,
        "WINDIR": system,
        "PATH": str(Path(system) / "System32"),
        # Supply host base paths once; Windows redirects them at process creation.
        "LOCALAPPDATA": os.environ["LOCALAPPDATA"],
        "USERPROFILE": os.environ["USERPROFILE"],
        "TEMP": str(temporary),
        "TMP": str(temporary),
    }
