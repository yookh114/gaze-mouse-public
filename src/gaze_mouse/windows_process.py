"""Camera child with atomic Windows Job membership and explicit pipe inheritance.

The default manages lifetime only. An optional prepared AppContainer policy is
verified before resuming the child. Profiles/ACLs are never created here, and the
independent camera privacy gate remains required.
"""

import ctypes as c
import math
import os
import subprocess
import sys
import threading
from contextlib import ExitStack, contextmanager
from ctypes import wintypes as w
from enum import StrEnum
from pathlib import Path

from .windows_isolation import AppContainerPolicy
from .windows_job import WindowsJob


class StartupInfo(c.Structure):
    _fields_ = [
        ("cb", w.DWORD),
        ("reserved", w.LPWSTR),
        ("desktop", w.LPWSTR),
        ("title", w.LPWSTR),
        ("x", w.DWORD),
        ("y", w.DWORD),
        ("xsize", w.DWORD),
        ("ysize", w.DWORD),
        ("xchars", w.DWORD),
        ("ychars", w.DWORD),
        ("fill", w.DWORD),
        ("flags", w.DWORD),
        ("show", w.WORD),
        ("reserved_size", w.WORD),
        ("reserved_ptr", c.c_void_p),
        ("stdin", w.HANDLE),
        ("stdout", w.HANDLE),
        ("stderr", w.HANDLE),
    ]


class StartupInfoEx(c.Structure):
    _fields_ = [("startup", StartupInfo), ("attributes", c.c_void_p)]


class ProcessInfo(c.Structure):
    _fields_ = [("process", w.HANDLE), ("thread", w.HANDLE), ("pid", w.DWORD), ("tid", w.DWORD)]


def _kernel():
    kernel = c.WinDLL("kernel32", use_last_error=True)
    signatures = (
        (
            "InitializeProcThreadAttributeList",
            w.BOOL,
            [c.c_void_p, w.DWORD, w.DWORD, c.POINTER(c.c_size_t)],
        ),
        (
            "UpdateProcThreadAttribute",
            w.BOOL,
            [c.c_void_p, w.DWORD, c.c_size_t, c.c_void_p, c.c_size_t, c.c_void_p, c.c_void_p],
        ),
        ("DeleteProcThreadAttributeList", None, [c.c_void_p]),
        (
            "CreateProcessW",
            w.BOOL,
            [
                w.LPCWSTR,
                w.LPWSTR,
                c.c_void_p,
                c.c_void_p,
                w.BOOL,
                w.DWORD,
                c.c_void_p,
                w.LPCWSTR,
                c.POINTER(StartupInfoEx),
                c.POINTER(ProcessInfo),
            ],
        ),
        ("ResumeThread", w.DWORD, [w.HANDLE]),
        ("WaitForSingleObject", w.DWORD, [w.HANDLE, w.DWORD]),
        ("GetExitCodeProcess", w.BOOL, [w.HANDLE, c.POINTER(w.DWORD)]),
        ("CloseHandle", w.BOOL, [w.HANDLE]),
        ("LocalFree", c.c_void_p, [c.c_void_p]),
    )
    for name, result, arguments in signatures:
        function = getattr(kernel, name)
        function.restype, function.argtypes = result, arguments
    return kernel


def _check(result, stage):
    if not result:
        raise c.WinError(c.get_last_error(), stage)


class CameraLaunchCleanupError(RuntimeError):
    """Transfer an incompletely cleaned launch owner; never discard its authority."""

    def __init__(self, process):
        super().__init__("camera_launch_cleanup_unconfirmed")
        self.process = process


class CameraLaunchMode(StrEnum):
    AUTOMATIC = "automatic"
    SUSPENDED = "suspended_policy_preparation"


@contextmanager
def _pipe():
    read_fd, write_fd = os.pipe()
    reader = writer = None
    try:
        reader = os.fdopen(read_fd, "rb")
        writer = os.fdopen(write_fd, "wb", buffering=0)
        yield reader, writer
    finally:
        try:
            if reader is None:
                os.close(read_fd)
            else:
                reader.close()
        finally:
            if writer is None:
                os.close(write_fd)
            else:
                writer.close()


class WindowsCameraProcess:
    """A narrowly scoped Popen-like owner; never falls back to an unguarded launch."""

    def __init__(
        self,
        command: list[str],
        environment: dict[str, str],
        *,
        isolation: AppContainerPolicy | None = None,
        launch_mode: CameraLaunchMode = CameraLaunchMode.AUTOMATIC,
    ):
        if sys.platform != "win32":
            raise OSError("Windows camera process requires Windows")
        if (
            not isinstance(command, list)
            or not command
            or any(not isinstance(item, str) or "\0" in item for item in command)
        ):
            raise ValueError("invalid_camera_command")
        if not Path(command[0]).is_absolute():
            raise ValueError("camera_executable_must_be_absolute")
        if (
            not isinstance(environment, dict)
            or not environment
            or any(
                not isinstance(key, str)
                or not key
                or "=" in key
                or "\0" in key
                or not isinstance(value, str)
                or "\0" in value
                for key, value in environment.items()
            )
        ):
            raise ValueError("invalid_camera_environment")
        if len({key.casefold() for key in environment}) != len(environment):
            raise ValueError("duplicate_camera_environment")
        if isolation is not None and not isinstance(isolation, AppContainerPolicy):
            raise ValueError("invalid_camera_isolation")
        if not isinstance(launch_mode, CameraLaunchMode):
            raise ValueError("invalid_camera_launch_mode")
        if launch_mode is CameraLaunchMode.SUSPENDED and isolation is None:
            raise ValueError("suspended_camera_requires_isolation")
        self.isolation_verified = False
        self.args = list(command)
        self.returncode = None
        self._handle = None
        self._closed = False
        self._job = None
        self._pending_thread = None
        self._resume_requested = False
        self._launch_mode, self._isolation = launch_mode, isolation
        self._job_quiescent = False
        self._files = ExitStack()
        self._lock = threading.RLock()
        self._kernel = _kernel()
        self.stdin = self.stdout = None
        self.pid = None
        try:
            self._launch(environment, isolation)
        except BaseException:
            # Keep ownership if Job/exit/pipe cleanup cannot be confirmed by the caller.
            cleanup_error = None
            try:
                if self._job is not None:
                    try:
                        if self._handle is not None:
                            self.stop_and_wait()
                        self._job.close()
                    except (OSError, RuntimeError) as error:
                        cleanup_error = error
                if self._handle is not None:
                    if self._kernel.WaitForSingleObject(self._handle, 3000) != 0:
                        raise RuntimeError("failed_camera_launch_did_not_stop")
                if cleanup_error is not None:
                    raise cleanup_error
                self._close_pending_thread()
                if self._handle is not None:
                    _check(self._kernel.CloseHandle(self._handle), "close_failed_camera_launch")
                    self._handle = None
                self._files.close()
                self._closed = True
            except BaseException as error:
                raise CameraLaunchCleanupError(self) from error
            raise

    def _launch(self, environment, isolation):
        import msvcrt

        self._job = WindowsJob()
        size = c.c_size_t()
        count = 3 if isolation is not None else 2
        self._kernel.InitializeProcThreadAttributeList(None, count, 0, c.byref(size))
        if not 0 < size.value <= 65536:
            raise OSError(c.get_last_error(), "camera_attribute_size")
        attributes = c.create_string_buffer(size.value)
        _check(
            self._kernel.InitializeProcThreadAttributeList(attributes, count, 0, c.byref(size)),
            "camera_attributes",
        )
        info = ProcessInfo()
        attribute_resources = ExitStack()
        try:
            self._job.bind_startup(attributes)
            container = (
                attribute_resources.enter_context(isolation.bind_startup(attributes, self._kernel))
                if isolation is not None
                else None
            )
            child_input, self.stdin = self._files.enter_context(_pipe())
            self.stdout, child_output = self._files.enter_context(_pipe())
            empty = self._files.enter_context(open(os.devnull, "wb", buffering=0))
            handles = (w.HANDLE * 3)(
                *(
                    msvcrt.get_osfhandle(stream.fileno())
                    for stream in (child_input, child_output, empty)
                )
            )
            inheritable = []
            try:
                for handle in handles:
                    os.set_handle_inheritable(handle, True)
                    inheritable.append(handle)
                _check(
                    self._kernel.UpdateProcThreadAttribute(
                        attributes, 0, 0x20002, handles, c.sizeof(handles), None, None
                    ),
                    "camera_pipe_handles",
                )
                startup = StartupInfoEx()
                startup.startup.cb = c.sizeof(startup)
                startup.startup.flags = 0x100  # STARTF_USESTDHANDLES
                startup.startup.stdin, startup.startup.stdout, startup.startup.stderr = handles
                startup.attributes = c.cast(attributes, c.c_void_p)
                command = c.create_unicode_buffer(subprocess.list2cmdline(self.args))
                block = c.create_unicode_buffer(
                    "\0".join(
                        f"{key}={value}"
                        for key, value in sorted(
                            environment.items(), key=lambda item: item[0].casefold()
                        )
                    )
                    + "\0"
                )
                _check(
                    self._kernel.CreateProcessW(
                        self.args[0],
                        command,
                        None,
                        None,
                        True,
                        0x08080404,  # NO_WINDOW | EXTENDED_STARTUPINFO | UNICODE_ENV | SUSPENDED
                        block,
                        str(Path(self.args[0]).parent),
                        c.byref(startup),
                        c.byref(info),
                    ),
                    "create_guarded_camera",
                )
                self._handle, self.pid = info.process, info.pid
            finally:
                for handle in inheritable:
                    os.set_handle_inheritable(handle, False)
            child_input.close()
            child_output.close()
            empty.close()
            if container is not None:
                container.verify(self._handle)
                self.isolation_verified = True
            if self._launch_mode is CameraLaunchMode.SUSPENDED:
                self._pending_thread, info.thread = info.thread, None
            elif self._kernel.ResumeThread(info.thread) == 0xFFFFFFFF:
                raise OSError(c.get_last_error(), "resume_guarded_camera")
        finally:
            if info.thread:
                self._kernel.CloseHandle(info.thread)
            self._kernel.DeleteProcThreadAttributeList(attributes)
            attribute_resources.close()

    def poll(self):
        with self._lock:
            if self.returncode is not None:
                return self.returncode
            if self._handle is None:
                raise RuntimeError("camera_process_handle_closed")
            status = self._kernel.WaitForSingleObject(self._handle, 0)
            if status == 258:  # WAIT_TIMEOUT
                return None
            if status != 0:
                raise OSError(c.get_last_error(), "poll_guarded_camera")
            code = w.DWORD()
            _check(self._kernel.GetExitCodeProcess(self._handle, c.byref(code)), "camera_exit_code")
            self.returncode = code.value
            return self.returncode

    def wait(self, timeout):
        if type(timeout) not in (float, int) or not math.isfinite(timeout) or timeout < 0:
            raise ValueError("invalid_camera_wait_timeout")
        with self._lock:
            if self.returncode is not None:
                return self.returncode
            status = self._kernel.WaitForSingleObject(
                self._handle, min(0xFFFFFFFE, math.ceil(timeout * 1000))
            )
            if status == 258:
                raise subprocess.TimeoutExpired(self.args, timeout)
            if status != 0:
                raise OSError(c.get_last_error(), "wait_guarded_camera")
            return self.poll()

    def terminate(self):
        with self._lock:
            self._job.terminate()

    def verify_suspended(self, profile: AppContainerPolicy) -> None:
        """Own CREATE_SUSPENDED thread still unreleased by the policy lifecycle.

        Internal launch ownership is not an independent OS suspension attestation
        against another privileged process. Native activation remains blocked.
        """
        with self._lock:
            if (
                self._closed
                or self._launch_mode is not CameraLaunchMode.SUSPENDED
                or self._pending_thread is None
                or self._resume_requested
                or profile != self._isolation
                or not self.isolation_verified
                or self.poll() is not None
            ):
                raise RuntimeError("camera_worker_not_owned_suspended_profile")
            if not self._job.contains(self._handle):
                raise RuntimeError("camera_worker_owned_job_membership_unconfirmed")
            profile.verify_process(self._handle)
            if self.poll() is not None:
                raise RuntimeError("camera_worker_exited_during_verification")

    def resume_after_policy(self, profile: AppContainerPolicy) -> None:
        """Called only after policy readback; callers own authorization and failure cleanup."""
        with self._lock:
            self.verify_suspended(profile)
            self._resume_requested = True
            count = self._kernel.ResumeThread(self._pending_thread)
            if count == 0xFFFFFFFF:
                raise OSError(c.get_last_error(), "resume_guarded_camera")
            if count != 1:
                raise RuntimeError("camera_worker_suspend_count_changed")
            self._close_pending_thread()
            self.verify_running(profile)

    def verify_running(self, profile: AppContainerPolicy) -> None:
        """Verify the same live token and owned Job after the held thread was released."""
        with self._lock:
            if (
                self._closed
                or self._launch_mode is not CameraLaunchMode.SUSPENDED
                or self._pending_thread is not None
                or not self._resume_requested
                or self._job_quiescent
                or profile != self._isolation
                or not self.isolation_verified
                or self.poll() is not None
            ):
                raise RuntimeError("camera_worker_not_owned_running_profile")
            if not self._job.contains(self._handle):
                raise RuntimeError("camera_worker_owned_job_membership_unconfirmed")
            profile.verify_process(self._handle)
            if self.poll() is not None:
                raise RuntimeError("camera_worker_exited_during_verification")

    def stop_and_wait(self) -> None:
        """Retain the owned Job until all members and the primary worker have exited."""
        with self._lock:
            if self._job_quiescent:
                return
            if self._closed or self._job is None:
                raise RuntimeError("camera_worker_quiescence_unconfirmed")
            self._job.terminate()
            self._job.wait_empty(3)
            # Exit-code retrieval can fail after termination; it is not the
            # evidence that the primary process and every owned writer stopped.
            status = self._kernel.WaitForSingleObject(self._handle, 3000)
            if status == 258:
                raise subprocess.TimeoutExpired(self.args, 3)
            if status != 0:
                raise OSError(c.get_last_error(), "wait_guarded_camera_stop")
            self._job_quiescent = True

    def _close_pending_thread(self):
        if self._pending_thread is not None:
            _check(self._kernel.CloseHandle(self._pending_thread), "close_suspended_camera_thread")
            self._pending_thread = None

    @property
    def closed(self):
        """True only after the Job, confirmed stopped child, and pipes were released."""
        with self._lock:
            return self._closed

    def close(self):
        with self._lock:
            if self._closed:
                return
            if self._handle is not None and not self._job_quiescent:
                self.stop_and_wait()
            # All modes retain the Job and pipes until every owned writer stops.
            if self._job is not None:
                self._job.close()
            if self._handle is None:
                self._close_pending_thread()
                self._files.close()
                self._closed = True
                return
            try:
                self.wait(3)
            finally:
                # Even an exit-code query failure must release a confirmed stopped child.
                if self._kernel.WaitForSingleObject(self._handle, 0) == 0:
                    try:
                        self._close_pending_thread()
                        _check(self._kernel.CloseHandle(self._handle), "close_guarded_camera")
                        self._handle = None
                    finally:
                        self._files.close()
                    self._closed = self._handle is None
