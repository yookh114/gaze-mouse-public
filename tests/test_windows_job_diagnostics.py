import builtins
import ctypes
import json
import sys
from types import SimpleNamespace

import pytest

from gaze_mouse import wfp_guard, windows_job_diagnostics
from gaze_mouse.windows_job_diagnostics import JobSnapshot


@pytest.mark.parametrize(
    "fault,inside,flags",
    [
        (None, False, 0),
        *[(None, True, flags) for flags in (0, 0x2000, 0x0800, 0x1000, 0x3800, 0xFFFFFFFF)],
        ("membership", False, 0),
        ("limits", True, 0),
        ("size", True, 0),
    ],
)
def test_job_queries_only_read_current_membership_and_immediate_limits(
    monkeypatch, fault, inside, flags
):
    calls = []

    class Function:
        def __init__(self, name):
            self.name = name

        def __call__(self, *args):
            calls.append(self.name)
            if self.name == "GetCurrentProcess":
                assert args == ()
                return 7
            if self.name == "IsProcessInJob":
                assert args[:2] == (7, None)
                args[2]._obj.value = inside
                return fault != "membership"
            handle, kind, data, size, returned = args
            assert handle is None and kind == 9 and size == ctypes.sizeof(data._obj)
            data._obj.basic.flags = flags
            returned._obj.value = size - 1 if fault == "size" else size
            return fault != "limits"

    api = SimpleNamespace(
        **{
            name: Function(name)
            for name in ("GetCurrentProcess", "IsProcessInJob", "QueryInformationJobObject")
        }
    )
    monkeypatch.setattr(windows_job_diagnostics.sys, "platform", "win32")
    monkeypatch.setattr(windows_job_diagnostics.c, "WinDLL", lambda *a, **kw: api, raising=False)
    monkeypatch.setattr(windows_job_diagnostics.c, "get_last_error", lambda: 5, raising=False)
    expected = (
        JobSnapshot(None, failure_reason="job_membership_query_failed", native_status=5)
        if fault == "membership"
        else JobSnapshot(True, failure_reason="job_limits_query_failed", native_status=5)
        if fault == "limits"
        else JobSnapshot(True, failure_reason="job_limits_size_mismatch")
        if fault == "size"
        else JobSnapshot(True, flags)
        if inside
        else JobSnapshot(False)
    )
    assert windows_job_diagnostics.read_current_job() == expected
    assert calls == ["GetCurrentProcess", "IsProcessInJob"] + (
        ["QueryInformationJobObject"] if inside and fault != "membership" else []
    )


@pytest.mark.parametrize("platform", ["linux", "win32"])
def test_unsupported_or_unavailable_api_has_fixed_failure_and_no_private_error(
    monkeypatch, platform
):
    def load(*args, **kwargs):
        if platform != "win32":
            pytest.fail("No native load outside Windows")
        raise OSError("private account and path")

    monkeypatch.setattr(windows_job_diagnostics.sys, "platform", platform)
    monkeypatch.setattr(windows_job_diagnostics.c, "WinDLL", load, raising=False)
    snapshot = windows_job_diagnostics.read_current_job()
    assert snapshot == JobSnapshot(
        None,
        failure_reason="job_api_unavailable" if platform == "win32" else "unsupported_platform",
    )
    assert "private" not in json.dumps(snapshot.as_report())


@pytest.mark.parametrize(
    "snapshot",
    [
        JobSnapshot(False),
        JobSnapshot(True, 0),
        JobSnapshot(True, 0x3800),
        JobSnapshot(None, failure_reason="job_api_unavailable"),
        JobSnapshot(None, failure_reason="job_membership_query_failed", native_status=5),
        JobSnapshot(True, failure_reason="job_limits_query_failed"),
        JobSnapshot(True, failure_reason="job_limits_size_mismatch"),
    ],
)
def test_snapshot_round_trip_preserves_failures_and_limits_without_independence_claim(snapshot):
    assert JobSnapshot.from_report(json.dumps(snapshot.as_report())) == snapshot
    assert "independent_lifetime_verified" not in snapshot.as_report()
    if snapshot.limit_flags == 0x3800:
        assert snapshot.as_report()["immediate_job_limits"] == {
            "limit_flags": 0x3800,
            "kill_on_job_close": True,
            "breakaway_ok": True,
            "silent_breakaway_ok": True,
        }


@pytest.mark.parametrize(
    "field,value",
    [
        ("extra", "private input"),
        ("in_job", 1),
        ("in_job", False),
        ("query_succeeded", 1),
        ("query_succeeded", False),
        ("limits_scope", "all_ancestor_jobs"),
        ("failure_reason", "private input"),
        ("native_status", 5),
        ("immediate_job_limits", []),
        ("immediate_job_limits", None),
    ],
)
def test_child_snapshot_rejects_extra_data_wrong_types_and_inconsistent_states(field, value):
    report = JobSnapshot(True, 0x2000).as_report()
    report[field] = value
    with pytest.raises(ValueError):
        JobSnapshot.from_report(json.dumps(report))


@pytest.mark.parametrize(
    "field,value",
    [
        ("limit_flags", True),
        ("limit_flags", -1),
        ("limit_flags", 2**32),
        ("limit_flags", 8192.0),
        ("kill_on_job_close", False),
        ("kill_on_job_close", 1),
        ("breakaway_ok", True),
        ("silent_breakaway_ok", True),
        ("extra", "private input"),
    ],
)
def test_child_limit_bits_must_match_unsigned_flags_and_boolean_types(field, value):
    report = JobSnapshot(True, 0x2000).as_report()
    report["immediate_job_limits"][field] = value
    with pytest.raises(ValueError):
        JobSnapshot.from_report(json.dumps(report))


@pytest.mark.parametrize("text", ["not json", "[]", "null", " " * 1025])
def test_malformed_or_oversize_child_response_is_rejected(text):
    with pytest.raises(ValueError):
        JobSnapshot.from_report(text)


@pytest.mark.parametrize(
    "snapshot",
    [
        JobSnapshot(True, 0x2000),
        JobSnapshot(True, failure_reason="job_limits_query_failed", native_status=5),
    ],
)
def test_guard_job_info_mode_never_imports_wfp_engine_or_arms_guard(monkeypatch, capsys, snapshot):
    original_import = builtins.__import__

    def checked_import(name, *args, **kwargs):
        assert "windows_event_collection" not in name
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", checked_import)
    monkeypatch.setattr(sys, "argv", ["wfp_guard.py", "--read-only-job-info"])
    monkeypatch.setattr(windows_job_diagnostics, "read_current_job", lambda: snapshot)
    monkeypatch.setattr(wfp_guard, "serve", lambda *a, **kw: pytest.fail("No recovery request"))
    monkeypatch.setattr(
        wfp_guard, "_verify_independent_lifetime", lambda: pytest.fail("Separate query-only mode")
    )
    assert wfp_guard.main() == (0 if snapshot.failure_reason is None else 1)
    assert json.loads(capsys.readouterr().out) == snapshot.as_report()


def test_successful_job_info_never_relaxes_the_normal_guard_gate(monkeypatch, capsys):
    monkeypatch.setattr(windows_job_diagnostics, "read_current_job", lambda: JobSnapshot(True, 0))
    monkeypatch.setattr(sys, "argv", ["wfp_guard.py", "--read-only-job-info"])
    assert wfp_guard.main() == 0
    assert json.loads(capsys.readouterr().out)["in_job"] is True

    def reject():
        raise wfp_guard.RecoveryGuardError("recovery_guard_not_independent")

    monkeypatch.setattr(wfp_guard, "_verify_independent_lifetime", reject)
    monkeypatch.setattr(wfp_guard, "serve", lambda *a, **kw: pytest.fail("No armed recovery"))
    monkeypatch.setattr(sys, "argv", ["wfp_guard.py"])
    assert wfp_guard.main() == 1 and capsys.readouterr().out == "job_bound\n"
