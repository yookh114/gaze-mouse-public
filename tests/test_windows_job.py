import ctypes
import gc
import json
import os
import queue
import subprocess
import sys
import threading
from types import SimpleNamespace

import pytest

from gaze_mouse import windows_job
from gaze_mouse.windows_job import WindowsJob


@pytest.mark.parametrize("failure", [False, True])
def test_startup_binding_retains_job_array_and_fails_closed(monkeypatch, failure):
    calls = []
    job = WindowsJob.__new__(WindowsJob)
    job._handle = 123
    job._startup_jobs = None

    def update(attributes, flags, kind, pointer, size, previous, returned):
        assert attributes == 456 and flags == 0 and kind == 0x2000D
        assert size == ctypes.sizeof(ctypes.c_void_p)
        assert previous is None and returned is None
        calls.append(ctypes.addressof(pointer))
        assert pointer[0] == 123
        return not failure

    job._kernel = SimpleNamespace(UpdateProcThreadAttribute=update)
    monkeypatch.setattr(windows_job.c, "get_last_error", lambda: 5, raising=False)
    if failure:
        with pytest.raises(OSError, match="bind_child_job"):
            job.bind_startup(456)
    else:
        job.bind_startup(456)
        gc.collect()
        assert ctypes.addressof(job._startup_jobs) == calls[0]
        job.bind_startup(456)
        assert calls == [calls[0], calls[0]]
    job._handle = None
    with pytest.raises(RuntimeError, match="closed"):
        job.bind_startup(456)


@pytest.mark.parametrize("failure", [None, "create", "configure", "assign", "close"])
def test_job_failures_never_silently_disable_cleanup(monkeypatch, failure):
    calls = []

    def create(attributes, name):
        assert attributes is None and name is None  # No inherited handle or shared job name.
        calls.append("create")
        return None if failure == "create" else 123

    def configure(handle, kind, limits, size):
        assert handle == 123 and kind == 9
        assert limits._obj.basic.flags == 0x2000
        assert size == ctypes.sizeof(windows_job._ExtendedLimits)
        calls.append("configure")
        return failure != "configure"

    def assign(handle, process):
        assert (handle, process) == (123, 456)
        calls.append("assign")
        return failure != "assign"

    def close(handle):
        assert handle == 123
        calls.append("close")
        return failure != "close"

    kernel = SimpleNamespace(
        CreateJobObjectW=create,
        SetInformationJobObject=configure,
        AssignProcessToJobObject=assign,
        TerminateJobObject=lambda *args: True,
        UpdateProcThreadAttribute=lambda *args: True,
        CloseHandle=close,
    )
    monkeypatch.setattr(windows_job.sys, "platform", "win32")
    monkeypatch.setattr(windows_job.c, "WinDLL", lambda *a, **kw: kernel, raising=False)
    monkeypatch.setattr(windows_job.c, "get_last_error", lambda: 5, raising=False)
    if failure:
        with pytest.raises(OSError, match=f"{failure}_child_job"):
            with WindowsJob() as job:
                job.assign(456)
    else:
        with WindowsJob() as job:
            job.assign(456)
        job.close()  # Idempotent cleanup; closed handles must never be reused.
        with pytest.raises(RuntimeError, match="closed"):
            job.assign(456)
    expected = {
        None: ["create", "configure", "assign", "close"],
        "create": ["create"],
        "configure": ["create", "configure", "close"],
        "assign": ["create", "configure", "assign", "close"],
        "close": ["create", "configure", "assign", "close"],
    }
    assert calls == expected[failure]


@pytest.mark.parametrize("failure", [False, True])
def test_terminating_job_stops_all_owned_members_without_closing_handle(monkeypatch, failure):
    calls = []
    job = WindowsJob.__new__(WindowsJob)
    job._handle = 123
    job._kernel = SimpleNamespace(
        TerminateJobObject=lambda handle, code: calls.append((handle, code)) or not failure
    )
    monkeypatch.setattr(windows_job.c, "get_last_error", lambda: 5, raising=False)
    if failure:
        with pytest.raises(OSError, match="terminate_child_job"):
            job.terminate()
    else:
        job.terminate()
    assert calls == [(123, 1)] and job._handle == 123
    job._handle = None
    with pytest.raises(RuntimeError, match="child_job_closed"):
        job.terminate()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows job object integration")
@pytest.mark.parametrize(
    "mode", ["baseline", "normal", "abrupt", "atomic_normal", "atomic_abrupt", "atomic_suspended"]
)
def test_real_job_stops_its_sleeping_child_even_after_abrupt_owner_exit(mode):
    # Owned helpers only: no camera, MediaPipe, socket, profile, or system policy changes.
    program = """
import ctypes, json, os, subprocess, sys
from contextlib import nullcontext
from gaze_mouse.windows_job import WindowsJob
with WindowsJob() if sys.argv[1] != 'baseline' else nullcontext() as job:
    if sys.argv[1].startswith('atomic_'):
        from scripts.appcontainer_probe import WindowsContainer, StartupInfoEx, ProcessInfo
        # Reuse ABI definitions only; no profile, ACL, network, or AppContainer token.
        api = WindowsContainer()
        size = ctypes.c_size_t()
        api.kernel.InitializeProcThreadAttributeList(None, 1, 0, ctypes.byref(size))
        attributes = ctypes.create_string_buffer(size.value)
        assert api.kernel.InitializeProcThreadAttributeList(
            attributes, 1, 0, ctypes.byref(size)
        )
        job.bind_startup(attributes)
        startup = StartupInfoEx()
        startup.startup.cb = ctypes.sizeof(startup)
        startup.attributes = ctypes.cast(attributes, ctypes.c_void_p)
        info = ProcessInfo()
        command = ctypes.create_unicode_buffer(subprocess.list2cmdline(
            [sys.executable, '-c', 'import time; time.sleep(30)']
        ))
        try:
            assert api.kernel.CreateProcessW(
                sys.executable, command, None, None, False, 0x08080004,
                None, None, ctypes.byref(startup), ctypes.byref(info)
            ), ctypes.get_last_error()
            # Exercise abrupt owner loss before resuming the newly created process.
            if sys.argv[1] != 'atomic_suspended':
                assert api.kernel.ResumeThread(info.thread) != 0xFFFFFFFF
            print(json.dumps({'child': info.pid}), flush=True)
            sys.stdin.buffer.read(1)
            if sys.argv[1] != 'atomic_normal':
                os._exit(0)
        finally:
            if info.thread:
                api.kernel.CloseHandle(info.thread)
            if info.process:
                api.kernel.CloseHandle(info.process)
            api.kernel.DeleteProcThreadAttributeList(attributes)
        raise SystemExit(0)
    child = subprocess.Popen(
        [sys.executable, '-c', 'import time; time.sleep(30)'],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    try:
        if job is not None:
            job.assign(int(child._handle))
        print(json.dumps({'child': child.pid}), flush=True)
        sys.stdin.buffer.read(1)
        if sys.argv[1] == 'abrupt':
            os._exit(0)
    except BaseException:
        child.terminate()
        child.wait(timeout=3)
        raise
"""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel.WaitForSingleObject.restype = ctypes.c_uint32
    kernel.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    messages = queue.Queue()
    owner = subprocess.Popen(
        [sys.executable, "-c", program, mode],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=subprocess.CREATE_NO_WINDOW,
        env=os.environ.copy(),
    )
    reader = threading.Thread(target=lambda: messages.put(owner.stdout.readline(512)), daemon=True)
    reader.start()
    handle = None
    try:
        line = messages.get(timeout=10)
        assert line, "Job owner failed before starting its child"
        pid = json.loads(line)["child"]
        handle = kernel.OpenProcess(0x00100001, False, pid)  # Synchronize + terminate own helper.
        assert handle
        assert kernel.WaitForSingleObject(handle, 0) == 258  # Child was alive before owner exits.
        owner.stdin.write(b"x")
        owner.stdin.flush()
        owner.wait(timeout=5)
        assert owner.returncode == 0
        assert kernel.WaitForSingleObject(handle, 300 if mode == "baseline" else 3000) == (
            258 if mode == "baseline" else 0
        )
    finally:
        if owner.poll() is None:
            owner.terminate()
        owner.wait(timeout=5)
        if handle:
            if kernel.WaitForSingleObject(handle, 0) != 0:
                kernel.TerminateProcess(handle, 1)
                kernel.WaitForSingleObject(handle, 3000)
            kernel.CloseHandle(handle)
        reader.join(timeout=1)
        for stream in (owner.stdin, owner.stdout, owner.stderr):
            stream.close()
