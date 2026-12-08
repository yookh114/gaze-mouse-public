"""Read-only current-process job metadata; never proves lifetime independence."""

import ctypes as c
import json
import sys
from ctypes import wintypes as w
from dataclasses import dataclass

from .windows_job import _ExtendedLimits

_FAILURES = {
    "unsupported_platform",
    "job_api_unavailable",
    "job_membership_query_failed",
    "job_limits_query_failed",
    "job_limits_size_mismatch",
}


@dataclass(frozen=True)
class JobSnapshot:
    in_job: bool | None
    limit_flags: int | None = None
    failure_reason: str | None = None
    native_status: int | None = None

    def __post_init__(self):
        if (
            self.in_job is not None
            and type(self.in_job) is not bool
            or self.limit_flags is not None
            and (type(self.limit_flags) is not int or not 0 <= self.limit_flags < 2**32)
            or self.failure_reason is not None
            and (type(self.failure_reason) is not str or self.failure_reason not in _FAILURES)
            or self.native_status is not None
            and (type(self.native_status) is not int or not 0 < self.native_status < 2**32)
        ):
            raise ValueError("invalid_job_snapshot")
        if self.failure_reason is None:
            valid = (
                type(self.in_job) is bool
                and self.native_status is None
                and (self.limit_flags is not None if self.in_job else self.limit_flags is None)
            )
        else:
            expected_membership = (
                True
                if self.failure_reason in ("job_limits_query_failed", "job_limits_size_mismatch")
                else None
            )
            valid = (
                self.in_job is expected_membership
                and self.limit_flags is None
                and (
                    self.native_status is None
                    or self.failure_reason
                    in ("job_membership_query_failed", "job_limits_query_failed")
                )
            )
        if not valid:
            raise ValueError("invalid_job_snapshot")

    def as_report(self) -> dict:
        flags = self.limit_flags
        return {
            "query_succeeded": self.failure_reason is None,
            "in_job": self.in_job,
            "limits_scope": "immediate_job_only",
            "immediate_job_limits": None
            if flags is None
            else {
                "limit_flags": flags,
                "kill_on_job_close": bool(flags & 0x2000),
                "breakaway_ok": bool(flags & 0x0800),
                "silent_breakaway_ok": bool(flags & 0x1000),
            },
            "failure_reason": self.failure_reason,
            "native_status": self.native_status,
        }

    @classmethod
    def from_report(cls, text: str):
        if len(text) > 1024:
            raise ValueError("invalid_job_snapshot")
        value = json.loads(text)
        if type(value) is not dict or set(value) != {
            "query_succeeded",
            "in_job",
            "limits_scope",
            "immediate_job_limits",
            "failure_reason",
            "native_status",
        }:
            raise ValueError("invalid_job_snapshot")
        limits = value["immediate_job_limits"]
        if limits is not None and (
            type(limits) is not dict
            or set(limits)
            != {"limit_flags", "kill_on_job_close", "breakaway_ok", "silent_breakaway_ok"}
        ):
            raise ValueError("invalid_job_snapshot")
        snapshot = cls(
            value["in_job"],
            None if limits is None else limits["limit_flags"],
            value["failure_reason"],
            value["native_status"],
        )
        # Canonical JSON distinguishes booleans from integers and rejects extra data.
        if json.dumps(value, sort_keys=True) != json.dumps(snapshot.as_report(), sort_keys=True):
            raise ValueError("invalid_job_snapshot")
        return snapshot


def read_current_job() -> JobSnapshot:
    if sys.platform != "win32":
        return JobSnapshot(None, failure_reason="unsupported_platform")
    try:
        kernel = c.WinDLL("kernel32", use_last_error=True)
    except OSError:
        return JobSnapshot(None, failure_reason="job_api_unavailable")
    kernel.GetCurrentProcess.argtypes, kernel.GetCurrentProcess.restype = [], w.HANDLE
    kernel.IsProcessInJob.argtypes = [w.HANDLE, w.HANDLE, c.POINTER(w.BOOL)]
    kernel.IsProcessInJob.restype = w.BOOL
    kernel.QueryInformationJobObject.argtypes = [
        w.HANDLE,
        c.c_int,
        c.c_void_p,
        w.DWORD,
        c.POINTER(w.DWORD),
    ]
    kernel.QueryInformationJobObject.restype = w.BOOL
    inside = w.BOOL()
    if not kernel.IsProcessInJob(kernel.GetCurrentProcess(), None, c.byref(inside)):
        status = c.get_last_error()
        return JobSnapshot(
            None, failure_reason="job_membership_query_failed", native_status=status or None
        )
    if not inside.value:
        return JobSnapshot(False)
    limits, returned = _ExtendedLimits(), w.DWORD()
    # NULL queries only the immediate job, not the entire nested hierarchy or owner.
    if not kernel.QueryInformationJobObject(
        None, 9, c.byref(limits), c.sizeof(limits), c.byref(returned)
    ):
        status = c.get_last_error()
        return JobSnapshot(
            True, failure_reason="job_limits_query_failed", native_status=status or None
        )
    if returned.value != c.sizeof(limits):
        return JobSnapshot(True, failure_reason="job_limits_size_mismatch")
    return JobSnapshot(True, limits.basic.flags)
