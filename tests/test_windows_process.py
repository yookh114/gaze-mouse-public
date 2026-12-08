import ctypes
import json
import os
import queue
import subprocess
import sys
import threading
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from gaze_mouse import windows_process
from gaze_mouse.camera_worker import camera_environment
from gaze_mouse.windows_isolation import AppContainerPolicy, IsolationError
from gaze_mouse.windows_process import (
    CameraLaunchCleanupError,
    CameraLaunchMode,
    WindowsCameraProcess,
)


@pytest.fixture
def native_launcher(monkeypatch):
    events = []
    state = {"failure": None, "stopped": False, "wait": 258, "closed_files": []}

    class Job:
        def __init__(self):
            events.append("job_create")

        def bind_startup(self, attributes):
            events.append("bind_job")
            if state["failure"] == "job_bind":
                raise OSError("job_bind_failed")

        def close(self):
            events.append("job_close")
            if state.get("job_close_failure"):
                raise OSError("job_close_unconfirmed")
            if state.get("stop_unconfirmed"):
                return
            state["stopped"] = True

        def terminate(self):
            events.append("job_terminate")
            if state.get("job_terminate_failure"):
                raise OSError("job_terminate_unconfirmed")
            if not state.get("stop_unconfirmed"):
                state["stopped"] = True

        def contains(self, process):
            events.append(("job_contains", process))
            return state.get("job_member", True)

        def wait_empty(self, timeout):
            events.append("job_wait_empty")
            if state.get("job_query_failure"):
                raise OSError("job_accounting_unconfirmed")
            if state.get("active", 0) != 0:
                raise RuntimeError("child_job_quiescence_unconfirmed")

    def initialize(attributes, count, flags, size):
        assert count == state.get("attributes", 2) and flags == 0
        size._obj.value = 64
        return not (attributes is not None and state["failure"] == "initialize")

    def update(attributes, flags, kind, handles, size, previous, returned):
        assert kind == 0x20002 and flags == 0
        assert len(handles) == 3 and size == 3 * ctypes.sizeof(ctypes.c_void_p)
        assert previous is returned is None
        state["child_handles"] = list(handles)
        assert all(os.get_handle_inheritable(handle) for handle in handles)
        events.append("explicit_handles")
        return state["failure"] != "handles"

    def create(
        executable, command, process_attrs, thread_attrs, inherit, flags, env, cwd, startup, info
    ):
        assert executable == sys.executable and cwd == str(
            windows_process.Path(sys.executable).parent
        )
        assert command.value == subprocess.list2cmdline([sys.executable, "-c", "unused"])
        assert process_attrs is thread_attrs is None
        assert inherit is True and flags == 0x08080404
        assert startup._obj.startup.cb == ctypes.sizeof(windows_process.StartupInfoEx)
        assert startup._obj.startup.flags == 0x100
        assert [
            startup._obj.startup.stdin,
            startup._obj.startup.stdout,
            startup._obj.startup.stderr,
        ] == state["child_handles"]
        assert env[:].rstrip("\0").split("\0") == ["SystemRoot=C:\\Windows"]
        events.append("create_suspended")
        if state["failure"] == "create":
            return False
        info._obj.process, info._obj.thread, info._obj.pid = 100, 101, 102
        return True

    def resume(thread):
        assert thread == 101
        # Child ends were closed, and all inherited handles were restored first.
        assert all(handle in state["restored_handles"] for handle in state["child_handles"])
        events.append("resume")
        return 0xFFFFFFFF if state["failure"] == "resume" else state.get("resume_count", 1)

    def exit_code(process, code):
        assert process == 100
        code._obj.value = 7
        return state["failure"] != "exit_code"

    real_inheritable = os.set_handle_inheritable

    def set_inheritable(handle, value):
        if value and state["failure"] == "inherit" and state.get("restored_handles") is None:
            state["restored_handles"] = []
            raise OSError("inherit_failed")
        real_inheritable(handle, value)
        if not value:
            state.setdefault("restored_handles", []).append(handle)

    kernel = SimpleNamespace(
        InitializeProcThreadAttributeList=initialize,
        UpdateProcThreadAttribute=update,
        DeleteProcThreadAttributeList=lambda *args: events.append("delete_attributes"),
        CreateProcessW=create,
        ResumeThread=resume,
        WaitForSingleObject=lambda *args: (
            state.get("stop_wait_status", 0) if state["stopped"] else state["wait"]
        ),
        GetExitCodeProcess=exit_code,
        CloseHandle=lambda handle: events.append(("close", handle)) or True,
    )
    monkeypatch.setattr(windows_process, "_kernel", lambda: kernel)
    monkeypatch.setattr(windows_process, "WindowsJob", Job)
    monkeypatch.setattr(os, "set_handle_inheritable", set_inheritable)
    monkeypatch.setattr(ctypes, "get_last_error", lambda: 5, raising=False)
    return events, state


@pytest.mark.parametrize(
    "failure", ["initialize", "job_bind", "inherit", "handles", "create", "resume"]
)
def test_failed_native_launch_never_runs_without_guard_and_cleans_resources(
    native_launcher, failure
):
    events, state = native_launcher
    state["failure"] = failure
    with pytest.raises(OSError):
        WindowsCameraProcess([sys.executable, "-c", "unused"], {"SystemRoot": "C:\\Windows"})
    assert events[-1] == "job_close" or events[-1] == ("close", 100)
    if failure == "initialize":
        assert events == ["job_create", "job_close"]
    elif failure == "resume":
        assert events.index("bind_job") < events.index("create_suspended") < events.index("resume")
        assert events.index("delete_attributes") < events.index("job_close")
        assert ("close", 100) in events and ("close", 101) in events
    else:
        assert "resume" not in events
        assert ("close", 100) not in events
        assert events.index("delete_attributes") < events.index("job_close")


def test_native_poll_wait_terminate_and_idempotent_close(native_launcher):
    events, state = native_launcher
    child = WindowsCameraProcess([sys.executable, "-c", "unused"], {"SystemRoot": "C:\\Windows"})
    assert child.pid == 102 and child.poll() is None
    with pytest.raises(subprocess.TimeoutExpired):
        child.wait(0.01)
    child.terminate()
    assert child.wait(0.01) == child.poll() == 7
    child.close()
    child.close()
    assert child.stdin.closed and child.stdout.closed
    assert events.count(("close", 100)) == 1
    assert events.index("bind_job") < events.index("create_suspended") < events.index("resume")
    assert events.index("job_close") < events.index(("close", 100))


def test_native_exit_query_error_still_releases_stopped_process_and_pipes(native_launcher):
    events, state = native_launcher
    child = WindowsCameraProcess([sys.executable, "-c", "unused"], {"SystemRoot": "C:\\Windows"})
    state["failure"] = "exit_code"
    with pytest.raises(OSError):
        child.close()
    assert child.stdin.closed and child.stdout.closed
    assert events.count(("close", 100)) == 1
    child.close()
    assert events.count(("close", 100)) == 1


@pytest.mark.parametrize("primary_exited", [False, True])
@pytest.mark.parametrize("fault", ["active", "job_terminate_failure", "job_query_failure"])
def test_automatic_close_retains_all_owners_until_whole_job_stop_is_confirmed(
    native_launcher, primary_exited, fault
):
    events, state = native_launcher
    child = WindowsCameraProcess([sys.executable, "-c", "unused"], {"SystemRoot": "C:\\Windows"})
    state.update(stopped=primary_exited)
    state[fault] = 1
    if primary_exited:
        assert child.poll() == 7
    try:
        with pytest.raises((RuntimeError, OSError), match="unconfirmed"):
            child.close()
        assert not child.closed and child._handle == 100 and not child._job_quiescent
        assert not child.stdin.closed and not child.stdout.closed
        assert "job_close" not in events and ("close", 100) not in events
    finally:
        state[fault] = 0
        child.close()
    assert child.closed and child.stdin.closed and child.stdout.closed
    assert events.index("job_wait_empty") < events.index("job_close") < events.index(("close", 100))


def test_failed_automatic_launch_transfers_owner_until_descendants_are_confirmed_stopped(
    native_launcher,
):
    events, state = native_launcher
    state.update(failure="resume", active=1)
    process = None
    try:
        with pytest.raises(CameraLaunchCleanupError) as caught:
            WindowsCameraProcess([sys.executable, "-c", "unused"], {"SystemRoot": "C:\\Windows"})
        process = caught.value.process
        assert process.pid == 102 and not process.closed and process._handle == 100
        assert "job_close" not in events and ("close", 100) not in events
        assert not process.stdin.closed and not process.stdout.closed
    finally:
        state.update(failure=None, active=0)
        if process is not None:
            process.close()
    assert process.closed and events.count(("close", 100)) == 1


@pytest.mark.parametrize("status", [258, 0xFFFFFFFF])
def test_cached_primary_exit_never_bypasses_final_stop_wait(native_launcher, status):
    events, state = native_launcher
    child = WindowsCameraProcess([sys.executable, "-c", "unused"], {"SystemRoot": "C:\\Windows"})
    state["stopped"] = True
    assert child.poll() == 7
    state["stop_wait_status"] = status
    try:
        with pytest.raises((subprocess.TimeoutExpired, OSError)):
            child.close()
        assert not child.closed and not child._job_quiescent and child._handle == 100
        assert "job_close" not in events and ("close", 100) not in events
        assert not child.stdin.closed and not child.stdout.closed
    finally:
        state["stop_wait_status"] = 0
        child.close()
    assert child.closed and child.stdin.closed and child.stdout.closed


@pytest.mark.parametrize("fault", ["job_close_failure", "stop_unconfirmed"])
def test_failed_launch_transfers_owner_until_job_and_exit_are_confirmed(native_launcher, fault):
    events, state = native_launcher
    state["failure"] = "resume"
    state[fault] = True
    with pytest.raises(CameraLaunchCleanupError) as caught:
        WindowsCameraProcess([sys.executable, "-c", "unused"], {"SystemRoot": "C:\\Windows"})
    process = caught.value.process
    assert process.pid == 102 and not process.closed
    assert ("close", 100) not in events
    assert not process.stdin.closed and not process.stdout.closed
    state[fault] = False
    state["failure"] = None
    process.close()
    assert process.closed and process.stdin.closed and process.stdout.closed
    assert events.count(("close", 100)) == 1


@pytest.mark.parametrize("failure", [None, "bind", "verify"])
def test_requested_isolation_is_verified_before_resume_and_never_bypassed(
    native_launcher, monkeypatch, failure
):
    events, state = native_launcher
    state["attributes"] = 3

    @contextmanager
    def bind(policy, attributes, kernel):
        events.append("isolation_bound")
        if failure == "bind":
            raise IsolationError("bind_failed")

        def verify(handle):
            assert handle == 100
            events.append("isolation_verified")
            if failure == "verify":
                raise IsolationError("verify_failed")

        try:
            yield SimpleNamespace(verify=verify)
        finally:
            events.append("isolation_released")

    monkeypatch.setattr(AppContainerPolicy, "bind_startup", bind)
    arguments = ([sys.executable, "-c", "unused"], {"SystemRoot": "C:\\Windows"})
    policy = AppContainerPolicy("S-1-15-2-123-456-789")
    if failure:
        with pytest.raises(IsolationError):
            WindowsCameraProcess(*arguments, isolation=policy)
        assert "resume" not in events
        assert "job_close" in events
        if failure == "verify":
            assert ("close", 100) in events
    else:
        child = WindowsCameraProcess(*arguments, isolation=policy)
        try:
            assert child.isolation_verified
            assert events.index("create_suspended") < events.index("isolation_verified")
            assert events.index("isolation_verified") < events.index("resume")
            assert events.index("delete_attributes") < events.index("isolation_released")
        finally:
            child.close()


@pytest.mark.parametrize("timeout", [-1, float("nan"), float("inf"), "1", True])
def test_invalid_native_wait_timeout(native_launcher, timeout):
    child = WindowsCameraProcess([sys.executable, "-c", "unused"], {"SystemRoot": "C:\\Windows"})
    try:
        with pytest.raises(ValueError, match="invalid_camera_wait_timeout"):
            child.wait(timeout)
    finally:
        child.close()


@pytest.fixture
def deferred_camera(native_launcher, monkeypatch):
    events, state = native_launcher
    state["attributes"] = 3
    profile = AppContainerPolicy("S-1-15-2-11-22-33-44-55-66-77")

    @contextmanager
    def bind(policy, attributes, kernel):
        yield SimpleNamespace(verify=lambda handle: events.append("initial_token_verify"))

    def verify(policy, handle):
        assert policy == profile and handle == 100
        events.append("held_token_recheck")
        if state.get("token_fault"):
            raise IsolationError("worker_token_changed")

    monkeypatch.setattr(AppContainerPolicy, "bind_startup", bind)
    monkeypatch.setattr(AppContainerPolicy, "verify_process", verify)
    child = WindowsCameraProcess(
        [sys.executable, "-c", "unused"],
        {"SystemRoot": "C:\\Windows"},
        isolation=profile,
        launch_mode=CameraLaunchMode.SUSPENDED,
    )
    yield child, profile, events, state
    state.update(failure=None, active=0, job_close_failure=False, token_fault=False)
    child.close()


def test_deferred_launch_never_resumes_and_retains_initial_thread_until_whole_job_stops(
    deferred_camera,
):
    child, profile, events, _ = deferred_camera
    assert "resume" not in events and ("close", 101) not in events
    child.verify_suspended(profile)
    assert events[-2:] == [("job_contains", 100), "held_token_recheck"]
    child.stop_and_wait()
    assert events[-2:] == ["job_terminate", "job_wait_empty"]
    assert "job_close" not in events and ("close", 101) not in events
    child.close()
    assert events.index("job_wait_empty") < events.index("job_close") < events.index(("close", 101))
    assert child.closed and child.stdin.closed and child.stdout.closed


@pytest.mark.parametrize("change", ["job", "token", "exit", "profile"])
def test_deferred_worker_recheck_rejects_wrong_job_token_exit_or_profile(deferred_camera, change):
    child, profile, events, state = deferred_camera
    if change == "job":
        state["job_member"] = False
    elif change == "token":
        state["token_fault"] = True
    elif change == "exit":
        state["stopped"] = True
    else:
        profile = AppContainerPolicy("S-1-15-2-111-22-33-44-55-66-77")
    with pytest.raises((RuntimeError, IsolationError)):
        child.verify_suspended(profile)
    assert "resume" not in events


def test_prepared_thread_resumes_once_then_rechecks_exact_live_owner(deferred_camera):
    child, profile, events, _ = deferred_camera
    with pytest.raises(RuntimeError, match="not_owned_running"):
        child.verify_running(profile)
    child.resume_after_policy(profile)
    child.verify_running(profile)
    assert child._pending_thread is None and not child.closed
    assert events.count("resume") == events.count(("close", 101)) == 1
    assert events.index("held_token_recheck") < events.index("resume")
    with pytest.raises(RuntimeError, match="not_owned_suspended"):
        child.resume_after_policy(profile)
    child.close()
    assert events.count("resume") == events.count(("close", 101)) == 1
    with pytest.raises(RuntimeError, match="not_owned_running"):
        child.verify_running(profile)


@pytest.mark.parametrize("count", [0, 2, 0xFFFFFFFF])
def test_resume_rejects_changed_suspend_count_without_a_second_resume(deferred_camera, count):
    child, profile, events, state = deferred_camera
    state["resume_count"] = count
    with pytest.raises((RuntimeError, OSError)):
        child.resume_after_policy(profile)
    assert child._pending_thread == 101 and not child.closed and "job_close" not in events
    with pytest.raises(RuntimeError, match="not_owned_suspended"):
        child.resume_after_policy(profile)
    assert events.count("resume") == 1


@pytest.mark.parametrize("change", ["job", "token", "exit", "profile"])
def test_running_worker_recheck_rejects_wrong_job_token_exit_or_profile(deferred_camera, change):
    child, profile, _, state = deferred_camera
    child.resume_after_policy(profile)
    if change == "job":
        state["job_member"] = False
    elif change == "token":
        state["token_fault"] = True
    elif change == "exit":
        state["stopped"] = True
    else:
        profile = AppContainerPolicy("S-1-15-2-111-22-33-44-55-66-77")
    with pytest.raises((RuntimeError, IsolationError)):
        child.verify_running(profile)


def test_primary_exit_does_not_prove_descendants_stopped_and_job_owner_is_retained(deferred_camera):
    child, _, events, state = deferred_camera
    state.update(stopped=True, active=1)
    with pytest.raises(RuntimeError, match="quiescence_unconfirmed"):
        child.stop_and_wait()
    assert not child._job_quiescent and "job_close" not in events
    assert child._pending_thread == 101 and child._handle == 100
    state["active"] = 0
    child.stop_and_wait()
    assert child._job_quiescent


def test_deferred_thread_close_failure_remains_owned_for_cleanup_retry(deferred_camera):
    child, _, events, _ = deferred_camera
    original = child._kernel.CloseHandle
    child._kernel.CloseHandle = lambda handle: False if handle == 101 else original(handle)
    with pytest.raises(OSError, match="close_suspended_camera_thread"):
        child.close()
    assert not child.closed and child._pending_thread == 101 and child._handle == 100
    child._kernel.CloseHandle = original
    child.close()
    assert child.closed and events.count(("close", 101)) == 1


@pytest.mark.parametrize(
    "mode", [None, True, "suspended_policy_preparation", CameraLaunchMode.SUSPENDED]
)
def test_bad_or_unisolated_deferred_mode_is_rejected_before_native_launch(native_launcher, mode):
    events, _ = native_launcher
    with pytest.raises(ValueError):
        WindowsCameraProcess([sys.executable], {"SystemRoot": "C:\\Windows"}, launch_mode=mode)
    assert events == []


@pytest.mark.parametrize(
    "environment",
    [None, [], {}, {"key": "value\0"}, {"a=b": "value"}, {"a": 1}, {"path": "a", "PATH": "b"}],
)
def test_invalid_environment_is_rejected_before_native_launch(native_launcher, environment):
    events, _ = native_launcher
    with pytest.raises(ValueError):
        WindowsCameraProcess([sys.executable], environment)
    assert not events


def test_camera_environment_excludes_secrets_proxies_and_python_injection(monkeypatch):
    monkeypatch.setenv("JEV_API_KEY", "test-secret")
    monkeypatch.setenv("GH_TOKEN", "test-secret")
    monkeypatch.setenv("HTTP_PROXY", "http://invalid.example")
    monkeypatch.setenv("PYTHONPATH", "untrusted-python")
    monkeypatch.setenv("PYTHONHOME", "untrusted-python")
    monkeypatch.setenv("PATH", "untrusted-library")
    result = camera_environment()
    assert set(result) <= {
        "SystemRoot",
        "WINDIR",
        "PATH",
        "TEMP",
        "TMP",
        "USERPROFILE",
        "LOCALAPPDATA",
        "APPDATA",
        "PYTHONNOUSERSITE",
        "PYTHONUTF8",
        "PYINSTALLER_RESET_ENVIRONMENT",
    }
    assert "test-secret" not in result.values()
    assert "untrusted-library" not in result["PATH"]
    assert "untrusted-python" not in result.values()
    assert result["PYTHONNOUSERSITE"] == result["PYINSTALLER_RESET_ENVIRONMENT"] == "1"


def test_frozen_environment_resets_bootloader_and_never_copies_parent_internals(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("_PYI_APPLICATION_HOME_DIR", "parent-runtime")
    monkeypatch.setenv("_PYI_ARCHIVE_FILE", "parent-archive")
    result = camera_environment()
    assert result["PATH"].split(os.pathsep) == [
        str(windows_process.Path(result["SystemRoot"]) / "System32"),
        result["SystemRoot"],
    ]
    assert not any(key.startswith("_PYI_") for key in result)
    assert "parent-runtime" not in result.values() and "parent-archive" not in result.values()


def test_missing_system_root_is_an_error_not_full_environment_fallback(monkeypatch):
    monkeypatch.delenv("SystemRoot", raising=False)
    with pytest.raises(OSError, match="camera_system_root_missing"):
        camera_environment()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows native guarded process")
def test_real_guarded_pipes_unicode_arguments_and_clean_environment(monkeypatch):
    monkeypatch.setenv("GAZE_TEST_SECRET", "test-secret")
    code = "import json,os,sys; print(json.dumps([sys.argv[1:], 'GAZE_TEST_SECRET' in os.environ, sys.flags.no_user_site]),flush=True); sys.stdin.buffer.read(1)"
    child = WindowsCameraProcess(
        [sys.executable, "-c", code, '한글 "공백" 경로'], camera_environment()
    )
    try:
        assert json.loads(child.stdout.readline()) == [['한글 "공백" 경로'], False, 1]
        child.stdin.close()
        assert child.wait(3) == 0
    finally:
        child.close()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows camera owner lifecycle")
@pytest.mark.parametrize("abrupt", [False, True])
def test_product_worker_cannot_outlive_its_owner(abrupt):
    # No MediaPipe, camera, sockets, profiles, ACLs or real mouse input.
    program = """
import os, sys
from pathlib import Path
from gaze_mouse.camera_worker import CameraWorker
worker = CameraWorker(0, Path('unused'))
worker.command = [sys.executable, '-c', 'import time; time.sleep(30)']
worker.start()
assert worker.failure is None, worker.failure
print(worker.process.pid, flush=True)
sys.stdin.buffer.read(1)
if sys.argv[1] == 'abrupt':
    os._exit(0)
worker.close()
"""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    owner = subprocess.Popen(
        [sys.executable, "-c", program, "abrupt" if abrupt else "normal"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    messages = queue.Queue()
    reader = threading.Thread(target=lambda: messages.put(owner.stdout.readline(512)), daemon=True)
    reader.start()
    handle = None
    try:
        pid = int(messages.get(timeout=10))
        handle = kernel.OpenProcess(0x00100001, False, pid)
        assert handle and kernel.WaitForSingleObject(handle, 0) == 258
        owner.stdin.write(b"x")
        owner.stdin.flush()
        owner.wait(5)
        assert owner.returncode == 0
        assert kernel.WaitForSingleObject(handle, 3000) == 0
    finally:
        if owner.poll() is None:
            owner.terminate()
        owner.wait(5)
        if handle:
            if kernel.WaitForSingleObject(handle, 0) != 0:
                kernel.TerminateProcess(handle, 1)
                kernel.WaitForSingleObject(handle, 3000)
            kernel.CloseHandle(handle)
        reader.join(1)
        for stream in (owner.stdin, owner.stdout, owner.stderr):
            stream.close()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows descendant job lifetime")
@pytest.mark.parametrize("main_exits", [False, True])
def test_closing_native_owner_stops_descendants_even_after_main_child_exit(main_exits):
    code = "import subprocess,sys,time; descendant=subprocess.Popen([sys.executable,'-c','import time; time.sleep(30)'],creationflags=subprocess.CREATE_NO_WINDOW); print(descendant.pid,flush=True); "
    code += "raise SystemExit(0)" if main_exits else "time.sleep(30)"
    child = WindowsCameraProcess([sys.executable, "-c", code], camera_environment())
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = None
    try:
        pid = int(child.stdout.readline(512))
        handle = kernel.OpenProcess(0x00100001, False, pid)
        assert handle and kernel.WaitForSingleObject(handle, 0) == 258
        if main_exits:
            assert child.wait(3) == 0
        child.close()
        assert kernel.WaitForSingleObject(handle, 3000) == 0
        assert child.stdin.closed and child.stdout.closed
    finally:
        child.close()
        if handle:
            if kernel.WaitForSingleObject(handle, 0) != 0:
                kernel.TerminateProcess(handle, 1)
                kernel.WaitForSingleObject(handle, 3000)
            kernel.CloseHandle(handle)
