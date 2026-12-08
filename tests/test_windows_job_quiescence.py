import ctypes as c
from types import SimpleNamespace

import pytest

from gaze_mouse import windows_job


@pytest.fixture
def owned_job(monkeypatch):
    calls, state = (
        [],
        {"active": 2, "total": 3, "returned": None, "success": True, "member": 1, "time": 0},
    )

    def accounting(handle, kind, info, size, returned):
        assert handle == 123 and kind == 1 and size == c.sizeof(windows_job._Accounting)
        calls.append("accounting")
        info._obj.active, info._obj.total = state["active"], state["total"]
        returned._obj.value = size if state["returned"] is None else state["returned"]
        return state["success"]

    def membership(process, handle, member):
        assert process == 456 and handle == 123
        calls.append("membership")
        member._obj.value = state["member"]
        return state["success"]

    job = windows_job.WindowsJob.__new__(windows_job.WindowsJob)
    job._handle = 123
    job._kernel = SimpleNamespace(QueryInformationJobObject=accounting, IsProcessInJob=membership)
    monkeypatch.setattr(c, "get_last_error", lambda: 5, raising=False)
    monkeypatch.setattr(windows_job.time, "monotonic", lambda: state["time"])

    def advance(delay):
        state["time"] += delay
        if state.get("drain"):
            state["active"] = max(0, state["active"] - 1)

    monkeypatch.setattr(windows_job.time, "sleep", advance)
    return job, calls, state


def test_owned_job_query_uses_explicit_handle_and_waits_for_all_members(owned_job):
    job, calls, state = owned_job
    assert job.contains(456) and job.active_processes() == 2
    state["drain"] = True
    job.wait_empty(1)
    assert state["active"] == 0 and calls == [
        "membership",
        "accounting",
        "accounting",
        "accounting",
        "accounting",
    ]
    assert job._handle == 123


@pytest.mark.parametrize("fault", ["native", "short", "overlong", "count"])
def test_invalid_job_accounting_cannot_be_misreported_as_empty(owned_job, fault):
    job, _, state = owned_job
    if fault == "native":
        state["success"] = False
    elif fault in ("short", "overlong"):
        state["returned"] = c.sizeof(windows_job._Accounting) + (-1 if fault == "short" else 1)
    else:
        state["active"] = 4
    with pytest.raises((OSError, RuntimeError)):
        job.wait_empty(1)
    assert job._handle == 123


def test_wait_timeout_does_not_close_job_or_treat_termination_request_as_complete(owned_job):
    job, _, state = owned_job
    with pytest.raises(RuntimeError, match="quiescence_unconfirmed"):
        job.wait_empty(0.02)
    assert job._handle == 123 and state["active"] == 2


@pytest.mark.parametrize("timeout", [None, True, -1, 31, float("nan"), float("inf")])
def test_bad_job_timeout_does_not_query_or_wait(owned_job, timeout):
    job, calls, _ = owned_job
    with pytest.raises(ValueError):
        job.wait_empty(timeout)
    assert calls == []


def test_closed_or_failed_membership_query_is_not_an_empty_job(owned_job):
    job, _, state = owned_job
    state["success"] = False
    with pytest.raises(OSError):
        job.contains(456)
    state.update(success=True, member=2)
    with pytest.raises(RuntimeError):
        job.contains(456)
    job._handle = None
    with pytest.raises(RuntimeError, match="closed"):
        job.active_processes()
