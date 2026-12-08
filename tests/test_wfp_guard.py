import io
import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from gaze_mouse import wfp_guard
from gaze_mouse.windows_job import WindowsJob

SNAPSHOT = {
    "original_value": 0,
    "original_keywords": 3,
    "restore_collection": True,
    "restore_keywords": True,
}


@pytest.mark.parametrize("failure", ["write", "flush"])
@pytest.mark.parametrize("restore_fault", [None, "keywords", "collection"])
@pytest.mark.parametrize("failed_reply", [False, True])
def test_ready_delivery_failure_still_attempts_both_restorations(
    failure, restore_fault, failed_reply
):
    writes = []

    class Engine:
        value, keywords = 0, 3

        def __enter__(self):
            return self

        def __exit__(self, *args):
            writes.append("closed")

        def read(self):
            return self.value

        def read_keywords(self):
            return self.keywords

        def set(self, value):
            writes.append(("collection", value))
            if restore_fault == "collection":
                raise OSError("synthetic_fault")
            self.value = value

        def set_keywords(self, value):
            writes.append(("keywords", value))
            if restore_fault == "keywords":
                raise OSError("synthetic_fault")
            self.keywords = value

    engine = Engine()

    class Output(io.StringIO):
        def write(self, value):
            if value == "ready\n":
                engine.value, engine.keywords = 1, 7
                if failure == "write":
                    raise OSError("synthetic_ready_fault")
            if value == "failed\n" and failed_reply:
                raise OSError("synthetic_reply_fault")
            return super().write(value)

        def flush(self):
            if self.getvalue() == "ready\n" and failure == "flush":
                raise OSError("synthetic_ready_fault")

    source, output = io.StringIO(json.dumps(SNAPSHOT) + "\nrelease\n"), Output()
    if failed_reply:
        with pytest.raises(OSError, match="synthetic_reply_fault"):
            wfp_guard.serve(source, output, lambda: engine, timeout=0.1)
    else:
        assert wfp_guard.serve(source, output, lambda: engine, timeout=0.1) == 1
        assert output.getvalue().endswith("failed\n")
    assert writes == [("keywords", 3), ("collection", 0), "closed"]
    assert (engine.value, engine.keywords) == (
        1 if restore_fault == "collection" else 0,
        7 if restore_fault == "keywords" else 3,
    )


@pytest.mark.parametrize("fault", [None, "query", "inherited_job"])
def test_native_guard_must_have_independent_lifetime_before_readiness(monkeypatch, fault):
    calls = []

    class Function:
        def __init__(self, name):
            self.name = name

        def __call__(self, *args):
            calls.append(self.name)
            if self.name == "GetCurrentProcess":
                return 7
            assert args[:2] == (7, None)
            args[2]._obj.value = fault == "inherited_job"
            return fault != "query"

    api = SimpleNamespace(
        GetCurrentProcess=Function("GetCurrentProcess"), IsProcessInJob=Function("IsProcessInJob")
    )
    monkeypatch.setattr(wfp_guard.c, "WinDLL", lambda *args, **kwargs: api)
    if fault:
        with pytest.raises(wfp_guard.RecoveryGuardError):
            wfp_guard._verify_independent_lifetime()
    else:
        wfp_guard._verify_independent_lifetime()
    assert calls == ["GetCurrentProcess", "IsProcessInJob"]


@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_helper_uses_fixed_source_and_isolated_runtime_without_venv_launcher(
    monkeypatch, tmp_path, platform
):
    runtime = tmp_path / "base runtime"
    runtime.mkdir()
    executable = runtime / "python.exe"
    executable.touch()
    source = tmp_path / "프로젝트 ' 폴더" / "gaze_mouse" / "wfp_guard.py"
    source.parent.mkdir(parents=True)
    source.touch()
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(sys, "base_prefix", str(runtime))
    monkeypatch.setattr(
        sys,
        "executable",
        str(tmp_path / "virtual" / "python.exe") if platform == "win32" else str(executable),
    )
    monkeypatch.setattr(wfp_guard, "__file__", str(source))
    command = wfp_guard._helper_command(10)
    assert command[:4] == [str(executable), "-I", "-S", "-c"]
    assert command[5:] == [str(source.parent.parent), "--timeout", "10"]
    assert str(source.parent.parent) not in command[4]


@pytest.mark.parametrize("fault", ["runtime", "source", "frozen"])
def test_missing_runtime_source_or_frozen_app_never_falls_back_or_launches_helper(
    monkeypatch, tmp_path, fault
):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    if fault != "runtime":
        (runtime / "python.exe").touch()
    source = tmp_path / "gaze_mouse" / "wfp_guard.py"
    source.parent.mkdir()
    if fault != "source":
        source.touch()
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "base_prefix", str(runtime))
    monkeypatch.setattr(sys, "frozen", fault == "frozen", raising=False)
    monkeypatch.setattr(wfp_guard, "__file__", str(source))
    monkeypatch.setattr(wfp_guard.subprocess, "Popen", lambda *a, **kw: pytest.fail("No fallback"))
    guard = wfp_guard.RecoveryGuard()
    reason = {
        "runtime": "runtime_unavailable",
        "source": "source_unavailable",
        "frozen": "source_runtime_required",
    }[fault]
    with pytest.raises(wfp_guard.RecoveryGuardError, match=reason):
        guard.start(SNAPSHOT)
    guard.close()
    assert guard.process is guard.thread is None
    assert guard.report == {
        "started": False,
        "ready": False,
        "restoration_verified": False,
        "stopped": False,
        "pipes_closed": False,
    }


def test_real_bootstrap_loads_fixed_source_without_site_env_or_cwd_modules(monkeypatch, tmp_path):
    source_root = tmp_path / "고정 소스 ' 경로"
    package = source_root / "gaze_mouse"
    package.mkdir(parents=True)
    (package / "__init__.py").touch()
    probe = package / "wfp_guard.py"
    probe.write_text(
        "import json, sys\n"
        "print(json.dumps({'arguments': sys.argv[1:], 'isolated': sys.flags.isolated, "
        "'no_site': sys.flags.no_site, 'base_runtime': sys.prefix == sys.base_prefix, "
        "'source': __file__}))\n",
        encoding="utf-8",
    )
    ambient = tmp_path / "ambient"
    ambient.mkdir()
    (ambient / "gaze_mouse.py").write_text("raise RuntimeError('wrong module')", encoding="utf-8")
    (ambient / "sitecustomize.py").write_text(
        "raise RuntimeError('site executed')", encoding="utf-8"
    )
    monkeypatch.setattr(wfp_guard, "__file__", str(probe))
    command = wfp_guard._helper_command(5)
    environment = dict(os.environ, PYTHONPATH=str(ambient), PYTHONHOME=str(ambient))
    result = subprocess.run(
        command,
        cwd=ambient,
        env=environment,
        capture_output=True,
        text=True,
        timeout=5,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    assert result.returncode == 0 and result.stderr == ""
    assert json.loads(result.stdout) == {
        "arguments": ["--timeout", "5"],
        "isolated": 1,
        "no_site": 1,
        "base_runtime": True,
        "source": str(probe),
    }


def test_base_helper_refuses_owned_job_before_native_settings_access():
    command = wfp_guard._helper_command(1)
    # Block before main until the owned process has been assigned to its test job.
    bootstrap = "import sys; sys.stdin.readline(); " + command[4]
    with WindowsJob() as job:
        process = subprocess.Popen(
            [*command[:4], bootstrap, *command[5:]],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="ascii",
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            job.assign(int(process._handle))
            # Invalid JSON also prevents engine access if the job check regresses.
            stdout, stderr = process.communicate("\nnot-a-snapshot\n", timeout=5)
            assert (process.returncode, stdout, stderr) == (1, "job_bound\n", "")
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)
            for stream in (process.stdin, process.stdout, process.stderr):
                stream.close()


@pytest.mark.parametrize("command", ["release\n", "", "wrong\n"])
@pytest.mark.parametrize("fault", [None, "keyword_write", "collection_write", "verify", "snapshot"])
def test_protocol_restores_both_values_but_rejects_failed_or_ambiguous_results(command, fault):
    events = []

    class Engine:
        value = 1 if fault == "snapshot" else 0
        keywords = 3

        def __enter__(self):
            return self

        def __exit__(self, *args):
            events.append("close")

        def read(self):
            return self.value

        def read_keywords(self):
            return self.keywords

        def set(self, value):
            events.append(("collection", value))
            if fault == "collection_write":
                raise RuntimeError("fixed_failure")
            self.value = value

        def set_keywords(self, value):
            events.append(("keywords", value))
            if fault == "keyword_write":
                raise RuntimeError("fixed_failure")
            self.keywords = 7 if fault == "verify" else value

    engine = Engine()

    class Output(io.StringIO):
        def flush(self):
            if self.getvalue() == "ready\n":
                engine.value, engine.keywords = 1, 7

    output = Output()
    code = wfp_guard.serve(
        io.StringIO(json.dumps(SNAPSHOT) + "\n" + command), output, lambda: engine, timeout=1
    )
    assert code == (0 if fault is None and command != "wrong\n" else 1)
    assert events == (
        ["close"] if fault == "snapshot" else [("keywords", 3), ("collection", 0), "close"]
    )
    assert output.getvalue() == (
        "failed\n"
        if fault == "snapshot"
        else "ready\n" + ("restored\n" if fault is None else "failed\n")
    )


@pytest.mark.parametrize(
    "change",
    [
        {"original_value": True},
        {"original_value": 2},
        {"original_keywords": -1},
        {"original_keywords": 2**32},
        {"restore_collection": "yes"},
        {"restore_keywords": 1},
        {"original_value": 1},
        {"original_keywords": 7},
        {"other": 3},
    ],
)
def test_invalid_snapshot_never_opens_engine(change):
    output = io.StringIO()
    result = wfp_guard.serve(
        io.StringIO(json.dumps(SNAPSHOT | change) + "\n"),
        output,
        lambda: pytest.fail("No native API"),
    )
    assert result == 1 and output.getvalue() == "failed\n"


@pytest.mark.parametrize("timeout", [0, -1, 31, True, float("nan"), float("inf")])
def test_invalid_timeout_rejected_before_process_or_reader(timeout):
    with pytest.raises(ValueError):
        wfp_guard.RecoveryGuard(timeout=timeout)


def fixture_guard(monkeypatch, tmp_path, *, timeout=5):
    path = tmp_path / "synthetic-settings.json"
    path.write_text(json.dumps({"collection": 0, "keywords": 3, "restores": []}), encoding="utf-8")
    child = Path(__file__).with_name("fixtures") / "wfp_guard_child.py"
    original_popen = subprocess.Popen

    def launch(command, **kwargs):
        assert command[:4] == [str(Path(sys.base_prefix) / "python.exe"), "-I", "-S", "-c"]
        assert kwargs["close_fds"] is True and kwargs["stderr"] is subprocess.DEVNULL
        assert kwargs["creationflags"] == subprocess.CREATE_NO_WINDOW
        bootstrap = (
            "import runpy, sys; sys.path.insert(0, sys.argv.pop(1)); "
            "runpy.run_path(sys.argv.pop(1), run_name='__main__')"
        )
        return original_popen(
            [
                command[0],
                "-I",
                "-S",
                "-c",
                bootstrap,
                command[5],
                str(child),
                str(path),
                str(timeout),
            ],
            **kwargs,
        )

    monkeypatch.setattr(wfp_guard.subprocess, "Popen", launch)
    guard = wfp_guard.RecoveryGuard(timeout=timeout)
    guard.start(SNAPSHOT)
    guard.ensure_active()
    return guard, path


def test_real_helper_protocol_release_and_pipe_cleanup_without_native_settings(
    monkeypatch, tmp_path
):
    guard, path = fixture_guard(monkeypatch, tmp_path)
    path.write_text(json.dumps({"collection": 1, "keywords": 7, "restores": []}), encoding="utf-8")
    guard.close()
    guard.close()
    assert json.loads(path.read_text()) == {
        "collection": 0,
        "keywords": 3,
        "restores": [["keywords", 3], ["collection", 0]],
    }
    assert guard.report | {"pid": 0} == {
        "started": True,
        "ready": True,
        "restoration_verified": True,
        "stopped": True,
        "pipes_closed": True,
        "pid": 0,
        "independent_lifetime_verified": True,
    }
    assert not guard.thread.is_alive()


def test_deadline_recovers_but_parent_cannot_accept_expired_lease(monkeypatch, tmp_path):
    guard, path = fixture_guard(monkeypatch, tmp_path, timeout=0.5)
    path.write_text(json.dumps({"collection": 1, "keywords": 7, "restores": []}), encoding="utf-8")
    guard.process.wait(timeout=5)
    with pytest.raises(wfp_guard.RecoveryGuardError, match="not_active"):
        guard.ensure_active()
    with pytest.raises(wfp_guard.RecoveryGuardError, match="restore_unverified"):
        guard.close()
    assert json.loads(path.read_text())["collection"] == 0
    assert json.loads(path.read_text())["keywords"] == 3
    assert guard.report["stopped"] and guard.report["pipes_closed"]
    assert not guard.report["restoration_verified"]


def test_parent_process_termination_triggers_independent_mock_recovery(tmp_path):
    path = tmp_path / "synthetic-settings.json"
    path.write_text(json.dumps({"collection": 0, "keywords": 3, "restores": []}), encoding="utf-8")
    parent_file = Path(__file__).with_name("fixtures") / "wfp_guard_parent.py"
    parent = subprocess.Popen(
        [sys.executable, "-I", str(parent_file), str(path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    messages = queue.Queue(maxsize=2)
    reader = threading.Thread(
        target=wfp_guard._reader, args=(parent.stdout, messages, 32), daemon=True
    )
    reader.start()
    try:
        assert messages.get(timeout=5) == "parent-ready\n"
        parent.terminate()  # Only this test's owned process; never a user app.
        parent.wait(timeout=5)
        reader.join(timeout=1)
        assert not reader.is_alive()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            try:
                state = json.loads(path.read_text())
            except json.JSONDecodeError:
                time.sleep(0.01)
                continue
            if state["collection"] == 0 and state["keywords"] == 3:
                break
            time.sleep(0.01)
        assert state == {
            "collection": 0,
            "keywords": 3,
            "restores": [["keywords", 3], ["collection", 0]],
        }
    finally:
        if parent.poll() is None:
            parent.terminate()
            parent.wait(timeout=5)
        parent.stdout.close()
        parent.stderr.close()


@pytest.mark.parametrize(
    "failure,response",
    [
        ("recovery_guard_not_independent", "job_bound\n"),
        ("recovery_guard_job_query_failed", "job_query_failed\n"),
    ],
)
def test_main_reports_only_fixed_lifetime_failure_before_any_settings_read(
    monkeypatch, capsys, failure, response
):
    monkeypatch.setattr(sys, "argv", ["wfp_guard.py"])

    def verify():
        raise wfp_guard.RecoveryGuardError(failure)

    monkeypatch.setattr(wfp_guard, "_verify_independent_lifetime", verify)
    assert wfp_guard.main() == 1 and capsys.readouterr().out == response


@pytest.mark.parametrize(
    "response,reason", [("job_bound\n", "job_bound"), ("job_query_failed\n", "job_query_failed")]
)
def test_parent_discloses_fixed_lifetime_failure_and_closes_owned_pipes(
    monkeypatch, response, reason
):
    class Process:
        pid = 12
        stdin = io.StringIO()
        stdout = io.StringIO(response)

        def wait(self, **kwargs):
            return 1

    process = Process()
    monkeypatch.setattr(wfp_guard.subprocess, "Popen", lambda *args, **kwargs: process)
    guard = wfp_guard.RecoveryGuard()
    with pytest.raises(wfp_guard.RecoveryGuardError):
        guard.start(SNAPSHOT)
    assert guard.report["failure_reason"] == reason
    assert not guard.report["independent_lifetime_verified"]
    with pytest.raises(wfp_guard.RecoveryGuardError):
        guard.close()
    assert guard.report["stopped"] and guard.report["pipes_closed"]
