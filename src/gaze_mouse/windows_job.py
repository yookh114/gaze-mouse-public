"""Own a Windows child-process job; closing its last handle terminates members."""

import ctypes as c
import math
import sys
import time


class _BasicLimits(c.Structure):
    _fields_ = [
        ("process_time", c.c_int64),
        ("job_time", c.c_int64),
        ("flags", c.c_uint32),
        ("min_working_set", c.c_size_t),
        ("max_working_set", c.c_size_t),
        ("active_processes", c.c_uint32),
        ("affinity", c.c_size_t),
        ("priority", c.c_uint32),
        ("scheduling", c.c_uint32),
    ]


class _ExtendedLimits(c.Structure):
    _fields_ = [
        ("basic", _BasicLimits),
        ("io_counters", c.c_uint64 * 6),
        ("process_memory", c.c_size_t),
        ("job_memory", c.c_size_t),
        ("peak_process_memory", c.c_size_t),
        ("peak_job_memory", c.c_size_t),
    ]


class _Accounting(c.Structure):
    _fields_ = [
        ("times", c.c_int64 * 4),
        ("page_faults", c.c_uint32),
        ("total", c.c_uint32),
        ("active", c.c_uint32),
        ("terminated", c.c_uint32),
    ]


class WindowsJob:
    """An unnamed, non-inheritable job; prefer binding it at process creation."""

    def __init__(self):
        if sys.platform != "win32":
            raise OSError("Windows job objects require Windows")
        self._kernel = c.WinDLL("kernel32", use_last_error=True)
        for name, result, arguments in (
            ("CreateJobObjectW", c.c_void_p, [c.c_void_p, c.c_wchar_p]),
            ("SetInformationJobObject", c.c_int, [c.c_void_p, c.c_int, c.c_void_p, c.c_uint32]),
            ("AssignProcessToJobObject", c.c_int, [c.c_void_p, c.c_void_p]),
            ("TerminateJobObject", c.c_int, [c.c_void_p, c.c_uint32]),
            (
                "UpdateProcThreadAttribute",
                c.c_int,
                [
                    c.c_void_p,
                    c.c_uint32,
                    c.c_size_t,
                    c.c_void_p,
                    c.c_size_t,
                    c.c_void_p,
                    c.c_void_p,
                ],
            ),
            ("CloseHandle", c.c_int, [c.c_void_p]),
        ):
            function = getattr(self._kernel, name)
            function.restype, function.argtypes = result, arguments
        self._handle = self._kernel.CreateJobObjectW(None, None)
        self._startup_jobs = None
        if not self._handle:
            raise OSError(c.get_last_error(), "create_child_job")
        limits = _ExtendedLimits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE; no breakaway.
        if not self._kernel.SetInformationJobObject(
            self._handle, 9, c.byref(limits), c.sizeof(limits)
        ):
            error = c.get_last_error()
            self.close()
            raise OSError(error, "configure_child_job")

    def bind_startup(self, attributes) -> None:
        """Attach before CreateProcess; caller reserves one attribute-list entry.

        Keep this job alive until after DeleteProcThreadAttributeList. Windows retains
        the job-array pointer, so the array must not be a short-lived local variable.
        """
        if self._handle is None:
            raise RuntimeError("child_job_closed")
        if self._startup_jobs is None:
            self._startup_jobs = (c.c_void_p * 1)(self._handle)
        if not self._kernel.UpdateProcThreadAttribute(
            attributes, 0, 0x2000D, self._startup_jobs, c.sizeof(self._startup_jobs), None, None
        ):
            raise OSError(c.get_last_error(), "bind_child_job")

    def assign(self, process_handle: int) -> None:
        if self._handle is None:
            raise RuntimeError("child_job_closed")
        if not self._kernel.AssignProcessToJobObject(self._handle, process_handle):
            raise OSError(c.get_last_error(), "assign_child_job")

    def close(self) -> None:
        if self._handle is not None:
            if not self._kernel.CloseHandle(self._handle):
                raise OSError(c.get_last_error(), "close_child_job")
            self._handle = None

    def terminate(self) -> None:
        if self._handle is None:
            raise RuntimeError("child_job_closed")
        if not self._kernel.TerminateJobObject(self._handle, 1):
            raise OSError(c.get_last_error(), "terminate_child_job")

    def contains(self, process_handle: int) -> bool:
        """Read membership in this owned Job, never the caller's ambient Job."""
        if self._handle is None:
            raise RuntimeError("child_job_closed")
        if type(process_handle) is not int or process_handle <= 0:
            raise ValueError("invalid_child_process_handle")
        query = self._kernel.IsProcessInJob
        query.restype, query.argtypes = c.c_int, [c.c_void_p, c.c_void_p, c.POINTER(c.c_int)]
        member = c.c_int()
        if not query(process_handle, self._handle, c.byref(member)):
            raise OSError(c.get_last_error(), "query_child_job_membership")
        if member.value not in (0, 1):
            raise RuntimeError("invalid_child_job_membership")
        return bool(member.value)

    def active_processes(self) -> int:
        if self._handle is None:
            raise RuntimeError("child_job_closed")
        query = self._kernel.QueryInformationJobObject
        query.restype, query.argtypes = (
            c.c_int,
            [c.c_void_p, c.c_int, c.c_void_p, c.c_uint32, c.POINTER(c.c_uint32)],
        )
        info, returned = _Accounting(), c.c_uint32()
        if not query(self._handle, 1, c.byref(info), c.sizeof(info), c.byref(returned)):
            raise OSError(c.get_last_error(), "query_child_job_accounting")
        if returned.value != c.sizeof(info) or info.active > info.total:
            raise RuntimeError("invalid_child_job_accounting")
        return info.active

    def wait_empty(self, timeout: float = 3) -> None:
        if (
            type(timeout) not in (int, float)
            or not math.isfinite(timeout)
            or not 0 <= timeout <= 30
        ):
            raise ValueError("invalid_child_job_wait_timeout")
        deadline = time.monotonic() + timeout
        while self.active_processes() != 0:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError("child_job_quiescence_unconfirmed")
            time.sleep(min(remaining, 0.01))

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
