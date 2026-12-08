import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from gaze_mouse.windows_job_diagnostics import JobSnapshot


def module():
    path = Path(__file__).resolve().parents[1] / "scripts/check_job_lifetime.py"
    spec = importlib.util.spec_from_file_location("check_job_lifetime", path)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


@pytest.mark.parametrize(
    "fault",
    [
        None,
        "parent_query",
        "helper_query",
        "timeout",
        "start",
        "runtime",
        "malformed",
        "private",
        "exit",
    ],
)
def test_only_fixed_job_metadata_is_saved_without_wfp_or_independence_claim(monkeypatch, fault):
    check = module()
    parent = (
        JobSnapshot(None, failure_reason="job_membership_query_failed", native_status=5)
        if fault == "parent_query"
        else JobSnapshot(True, 0x3000)
    )
    helper = (
        JobSnapshot(True, failure_reason="job_limits_query_failed", native_status=5)
        if fault == "helper_query"
        else JobSnapshot(True, 0x2000)
    )
    monkeypatch.setattr(check, "read_current_job", lambda: parent)
    times = iter([1, 1.25])
    monkeypatch.setattr(check.time, "monotonic", lambda: next(times))

    def command(timeout):
        assert timeout == 10
        if fault == "runtime":
            raise RuntimeError("private runtime path")
        return ["fixed base runtime", "fixed source", "--timeout", "10"]

    def run(arguments, **kwargs):
        assert arguments == [
            "fixed base runtime",
            "fixed source",
            "--timeout",
            "10",
            "--read-only-job-info",
        ]
        assert kwargs == {
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.DEVNULL,
            "text": True,
            "encoding": "ascii",
            "close_fds": True,
            "timeout": 5,
            "creationflags": subprocess.CREATE_NO_WINDOW,
        }
        if fault == "timeout":
            raise subprocess.TimeoutExpired("private command", 5, output="private response")
        if fault == "start":
            raise OSError("private account")
        response = helper.as_report()
        if fault == "private":
            response["private"] = "private response"
        return SimpleNamespace(
            stdout="private malformed response" if fault == "malformed" else json.dumps(response),
            returncode=7 if fault == "exit" else 1 if fault == "helper_query" else 0,
        )

    monkeypatch.setattr(check, "_helper_command", command)
    monkeypatch.setattr(check.subprocess, "run", run)
    report = check.check()
    failure = {
        "timeout": "helper_query_timeout",
        "start": "helper_start_or_query_failed",
        "runtime": "helper_start_or_query_failed",
        "malformed": "helper_response_invalid",
        "private": "helper_response_invalid",
        "exit": "helper_exit_failed",
    }.get(fault)
    expected = {
        "check_kind": "job-lifetime-readonly",
        "windows_settings_written": False,
        "wfp_engine_opened": False,
        "camera_opened": False,
        "mediapipe_inference_requested": False,
        "network_probe_requested": False,
        "real_input_sent": False,
        "firewall_changed": False,
        "job_policy_changed": False,
        "independent_lifetime_verified": False,
        "network_privacy_verified": False,
        "helper_stopped": None if fault in ("start", "runtime") else True,
        "helper_pipes_closed": None if fault in ("start", "runtime") else True,
        "parent_job": parent.as_report(),
        "diagnostic_complete": fault is None,
        "elapsed_ms": 250,
    }
    if fault in (None, "parent_query", "helper_query", "exit"):
        expected["helper_job"] = helper.as_report()
    if failure:
        expected["failure_reason"] = failure
    assert report == expected
    assert "private" not in json.dumps(report)


@pytest.mark.parametrize("approve", [False, True])
def test_cli_requires_explicit_job_query_flag_and_preserves_existing_evidence(
    monkeypatch, tmp_path, approve
):
    check = module()
    path = tmp_path / "existing.json"
    path.write_text("existing evidence", encoding="utf-8")
    monkeypatch.setattr(check, "check", lambda: pytest.fail("No native calls"))
    monkeypatch.setattr(
        sys,
        "argv",
        ["check_job_lifetime.py", "--report", str(path)]
        + (["--read-only-job-check"] if approve else []),
    )
    with pytest.raises(SystemExit) as result:
        check.main()
    assert result.value.code == 2 and path.read_text() == "existing evidence"


@pytest.mark.parametrize("complete", [False, True])
def test_cli_new_report_is_saved_and_query_completion_is_not_a_safety_pass(
    monkeypatch, tmp_path, capsys, complete
):
    check = module()
    report = {"diagnostic_complete": complete, "independent_lifetime_verified": False}
    path = tmp_path / "report.json"
    monkeypatch.setattr(check, "check", lambda: report)
    monkeypatch.setattr(
        sys, "argv", ["check_job_lifetime.py", "--read-only-job-check", "--report", str(path)]
    )
    assert check.main() == (0 if complete else 1)
    assert json.loads(path.read_text()) == json.loads(capsys.readouterr().out) == report


def test_timeout_stops_only_the_owned_query_child_and_closes_output(monkeypatch):
    check = module()
    native_run, native_popen = subprocess.run, subprocess.Popen
    children = []

    def start(*args, **kwargs):
        child = native_popen(*args, **kwargs)
        children.append(child)
        return child

    def run(*args, **kwargs):
        kwargs["timeout"] = 0.2
        return native_run(*args, **kwargs)

    monkeypatch.setattr(check, "read_current_job", lambda: JobSnapshot(False))
    monkeypatch.setattr(
        check,
        "_helper_command",
        lambda timeout: [
            str(Path(sys.base_prefix) / "python.exe"),
            "-I",
            "-S",
            "-c",
            "import time; time.sleep(30)",
        ],
    )
    monkeypatch.setattr(check.subprocess, "Popen", start)
    monkeypatch.setattr(check.subprocess, "run", run)
    report = check.check()
    assert len(children) == 1
    assert children[0].poll() is not None and children[0].stdout.closed
    assert report["failure_reason"] == "helper_query_timeout"
    assert report["helper_stopped"] is report["helper_pipes_closed"] is True
    assert report["diagnostic_complete"] is report["independent_lifetime_verified"] is False


def test_cli_refuses_a_linked_report_ancestor_before_native_queries(monkeypatch, tmp_path):
    check = module()
    monkeypatch.setattr(check, "check", lambda: pytest.fail("No native calls"))
    monkeypatch.setattr(Path, "is_junction", lambda self: self == tmp_path)
    monkeypatch.setattr(
        sys,
        "argv",
        ["check_job_lifetime.py", "--read-only-job-check", "--report", str(tmp_path / "new.json")],
    )
    with pytest.raises(SystemExit) as result:
        check.main()
    assert result.value.code == 2 and not (tmp_path / "new.json").exists()
