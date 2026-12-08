"""Synthetic-only IPC experiment; never starts the camera or enables app tracking."""

import ctypes
import os
import re
import time
from contextlib import ExitStack
from ctypes import wintypes
from enum import Enum

from gaze_mouse.camera_protocol import MAX_MESSAGE_BYTES, decode_message


class WorkerCheckMode(str, Enum):
    OBSERVATIONS = "observations"
    EARLY_EOF = "early-eof"


def startup_timings(log, started):
    stages = {}
    allowed = {
        "python_entry",
        "main_ready",
        "imports_begin",
        "imports_ready",
        "detector_begin",
        "detector_ready",
        "worker_exit",
        "cancelled_before_import",
        "cancelled_before_detector",
    }
    for line in log.decode("utf-8", errors="replace").splitlines():
        match = re.fullmatch(r"GAZE_STARTUP ([a-z_]+) ([0-9]+\.[0-9]+)", line)
        if match and match[1] in allowed:
            elapsed = float(match[2]) - started
            if 0 <= elapsed <= 60:
                stages[match[1]] = round(elapsed * 1000)
    return stages


def collect_blank_observations(read_chunk, acknowledge, *, clock=time.monotonic, wait=time.sleep):
    deadline = clock() + 20
    pending = b""
    timestamps = []
    while len(timestamps) < 3:
        if clock() >= deadline:
            raise RuntimeError("worker_ipc_timeout")
        chunk = read_chunk()
        if chunk is None:
            wait(0.01)
            continue
        if not chunk:
            raise RuntimeError("worker_ipc_early_eof")
        pending += chunk
        while b"\n" in pending:
            line, pending = pending.split(b"\n", 1)
            try:
                kind, value = decode_message(line + b"\n")
            except (ValueError, TypeError, UnicodeError, RecursionError) as error:
                raise RuntimeError("worker_ipc_invalid_message") from error
            if kind != "observation" or value.confidence != 0 or value.features:
                raise RuntimeError("worker_ipc_not_blank")
            if len(timestamps) >= 3 or (timestamps and value.timestamp <= timestamps[-1]):
                raise RuntimeError("worker_ipc_invalid_sequence")
            timestamps.append(value.timestamp)
        if len(pending) > MAX_MESSAGE_BYTES or (len(timestamps) == 3 and pending):
            raise RuntimeError("worker_ipc_invalid_framing")
    acknowledge()  # Close stdin only after all expected observations were validated.
    return {"worker_observations_received": 3, "worker_timestamps_increasing": True}


def synthetic_worker_check(
    api, sid, directory, report, profile_environment, *, mode=WorkerCheckMode.OBSERVATIONS
):
    if not isinstance(mode, WorkerCheckMode):
        raise ValueError("invalid_worker_check_mode")
    if (
        report.get("public_ipv4_access_denied") is not True
        or report.get("isolation_token_checked") is not True
    ):
        raise RuntimeError("worker_requires_prior_token_and_denial_checks")
    import msvcrt

    temporary, environment = profile_environment(api, sid)
    log_path = temporary / "worker-synthetic.log"
    executable = directory / "runtime/GazeMouse-CameraWorker.exe"
    model = directory / "runtime/_internal/models/face_landmarker.task"
    peek = api.kernel.PeekNamedPipe
    peek.argtypes = [
        wintypes.HANDLE,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.c_void_p,
        ctypes.POINTER(wintypes.DWORD),
        ctypes.c_void_p,
    ]
    peek.restype = wintypes.BOOL
    report["mediapipe_started"] = None
    report["worker_check_mode"] = mode.value
    with ExitStack() as files:
        input_read, input_write = os.pipe()
        child_input = files.enter_context(os.fdopen(input_read, "rb", buffering=0))
        parent_input = files.enter_context(os.fdopen(input_write, "wb", buffering=0))
        output_read, output_write = os.pipe()
        parent_output = files.enter_context(os.fdopen(output_read, "rb", buffering=0))
        child_output = files.enter_context(os.fdopen(output_write, "wb", buffering=0))
        log = files.enter_context(log_path.open("wb"))
        stdio = tuple(
            msvcrt.get_osfhandle(stream.fileno()) for stream in (child_input, child_output, log)
        )
        read_handle = msvcrt.get_osfhandle(parent_output.fileno())

        def read_chunk():
            available = wintypes.DWORD()
            if not peek(read_handle, None, 0, None, ctypes.byref(available), None):
                if ctypes.get_last_error() == 109:  # ERROR_BROKEN_PIPE: child closed stdout.
                    return b""
                raise RuntimeError("worker_ipc_pipe_closed")
            if not available.value:
                return None
            return parent_output.read(min(available.value, MAX_MESSAGE_BYTES + 1))

        def on_started():
            # Parent must not keep the child's pipe ends open, or EOF is never observable.
            child_input.close()
            child_output.close()
            if mode is WorkerCheckMode.EARLY_EOF:
                parent_input.close()
            else:
                report.update(collect_blank_observations(read_chunk, parent_input.close))
            report["worker_eof_sent"] = True

        try:
            # Early EOF is sent before Python/runtime initialization, unlike the ready handshake.
            timeout_ms = 20000 if mode is WorkerCheckMode.EARLY_EOF else 5000
            report["worker_exit_wait_limit_ms"] = timeout_ms
            started = time.monotonic()
            code = api.run(
                executable,
                [
                    "--camera",
                    "0",
                    "--model",
                    str(model),
                    "--startup-timing",
                    "--synthetic",
                    "--profile-sid",
                    api.sid_text(sid),
                    "--isolation-device",
                    "none",
                ],
                sid,
                environment=environment,
                stdio=stdio,
                on_started=on_started,
                timeout_ms=timeout_ms,
            )
            report["worker_check_elapsed_ms"] = round((time.monotonic() - started) * 1000)
            report["worker_exit_code"] = code
            if code != 0:
                raise RuntimeError("isolated_worker_failed")
            if read_chunk() not in (None, b""):
                raise RuntimeError("worker_ipc_unexpected_trailing_output")
            if mode is WorkerCheckMode.EARLY_EOF:
                # No observations: whether native inference initialized is deliberately unknown.
                report["worker_early_eof_passed"] = True
            else:
                report.update(worker_ipc_passed=True, mediapipe_started=True)
        finally:
            log.flush()
            with log_path.open("rb") as stream:
                stream.seek(max(0, log_path.stat().st_size - 8192))
                log_tail = stream.read(8192)
                (directory / "worker-synthetic.log").write_bytes(log_tail)
                report["worker_startup_stages_ms"] = startup_timings(log_tail, started)
