import json
import queue
import subprocess
import sys
import threading
import time
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from gaze_mouse.camera_protocol import ERRORS, MAX_MESSAGE_BYTES, decode_message, encode_message
from gaze_mouse.camera_worker import CameraWorker, worker_command
from gaze_mouse.core import CameraPipelineSample, FrameObservation
from gaze_mouse.windows_process import CameraLaunchCleanupError


def observation(timestamp=123.0):
    return FrameObservation(timestamp, 1, (0.1,) * 8, 0.3, 0.05, 0.2, 0.3)


def packet(value):
    return (json.dumps(value) + "\n").encode()


def test_observation_roundtrip_contains_no_frames_or_extra_fields():
    value = observation()
    wire = encode_message("observation", value)
    assert decode_message(wire) == ("observation", value)
    assert json.loads(wire) == {
        "v": 1,
        "kind": "observation",
        "value": {
            **{k: v for k, v in asdict(value).items() if k not in ("face_center", "pipeline")},
            "features": list(value.features),
        },
    }


def test_pipeline_sample_roundtrips_without_a_face_or_picture():
    value = FrameObservation(123, 0, pipeline=CameraPipelineSample(9, 7, 123.01))
    wire = encode_message("observation", value)
    assert json.loads(wire)["v"] == 3
    assert decode_message(wire) == ("observation", value)


@pytest.mark.parametrize(
    "damage",
    [
        {"completed": True},
        {"completed": 10},
        {"offered": 0},
        {"callback_at": 122.9},
        {"image": "forbidden"},
    ],
)
def test_pipeline_metadata_remains_strictly_bounded(damage):
    original = FrameObservation(123, 0, pipeline=CameraPipelineSample(9, 7, 123.01))
    body = json.loads(encode_message("observation", original))
    body["value"]["pipeline"].update(damage)
    with pytest.raises(ValueError, match="invalid_pipeline|invalid_number"):
        decode_message(packet(body))


@pytest.mark.parametrize(
    "damage",
    [
        "version",
        "bool_version",
        "extra",
        "kind",
        "features",
        "missing",
        "nan",
        "infinity",
        "bool",
        "confidence",
        "negative_time",
        "eye",
        "private_field",
    ],
)
def test_malformed_observations_fail_closed(damage):
    body = json.loads(encode_message("observation", observation()))
    value = body["value"]
    if damage == "version":
        body["v"] = 2
    elif damage == "bool_version":
        body["v"] = True
    elif damage == "extra":
        body["image"] = "private"
    elif damage == "kind":
        body["kind"] = "execute"
    elif damage == "features":
        value["features"] = [0.1] * 7
    elif damage == "missing":
        del value["timestamp"]
    elif damage == "nan":
        value["features"][0] = float("nan")
    elif damage == "infinity":
        value["timestamp"] = float("inf")
    elif damage == "bool":
        value["confidence"] = True
    elif damage == "confidence":
        value["confidence"] = 2
    elif damage == "negative_time":
        value["timestamp"] = -1
    elif damage == "eye":
        value["left_eye_open"] = -0.1
    else:
        value["image"] = "private"
    with pytest.raises(ValueError):
        decode_message(packet(body))


@pytest.mark.parametrize("data", [b"x" * (MAX_MESSAGE_BYTES + 1), b"{}", b"[]\n", b"\xff\n"])
def test_malformed_framing(data):
    with pytest.raises((ValueError, UnicodeError)):
        decode_message(data)


def test_error_allowlist_hides_arbitrary_exception_text():
    assert decode_message(encode_message("error", "privacy_blocked")) == (
        "error",
        ERRORS["privacy_blocked"],
    )
    with pytest.raises(ValueError):
        encode_message("error", "private user directory or server details")


def test_synthetic_burst_keeps_all_three_samples_until_delayed_parent_polls():
    worker = CameraWorker(0, Path("unused"), synthetic=True)
    started = time.monotonic()
    packets = iter(
        encode_message("observation", FrameObservation(started + index * 0.001, 0))
        for index in range(3)
    )

    def readline(limit):
        value = next(packets)
        if worker.last_timestamp == started + 0.001:
            worker.closing.set()
        return value

    worker.process = SimpleNamespace(stdout=SimpleNamespace(readline=readline))
    worker._read()
    assert worker.failure is None and worker.mailbox.qsize() == 3
    samples = [worker.mailbox.get_nowait() for _ in range(3)]
    assert [value.timestamp for kind, value in samples] == [
        started + index * 0.001 for index in range(3)
    ]
    with pytest.raises(queue.Empty):
        worker.mailbox.get_nowait()


@pytest.mark.parametrize("damage", ["nonblank", "stale_blank", "stale_face"])
def test_synthetic_samples_are_validated_before_tracking_loss_masks_them(damage):
    worker = CameraWorker(0, Path("unused"), synthetic=True)
    timestamp = time.monotonic() - (1 if damage.startswith("stale") else 0)
    sample = (
        FrameObservation(timestamp, 0)
        if damage == "stale_blank"
        else FrameObservation(timestamp, 1, (0.1,) * 8)
    )
    worker.process = SimpleNamespace(
        stdout=SimpleNamespace(readline=lambda size: encode_message("observation", sample)),
        poll=lambda: 0,
    )
    worker._read()
    assert worker.failure == ERRORS["protocol_failed"] and worker.mailbox.empty()


def test_failed_launch_retains_the_transferred_owner_without_retry(monkeypatch):
    from gaze_mouse import camera_worker

    calls = []
    owned = SimpleNamespace(pid=123, closed=False)

    def launch(*args, **kwargs):
        calls.append((args, kwargs))
        raise CameraLaunchCleanupError(owned)

    monkeypatch.setattr(camera_worker, "WindowsCameraProcess", launch)
    worker = CameraWorker(0, Path("unused"))
    worker.start()
    assert worker.process is owned and worker.reader is None
    assert worker.failure == ERRORS["lifetime_guard_failed"] and len(calls) == 1


def test_frozen_worker_uses_distinct_executable_not_main_or_shell(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "GazeMouse.exe"))
    model = tmp_path / "model with spaces.task"
    assert worker_command(0, model) == [
        str(tmp_path / "GazeMouse-CameraWorker/GazeMouse-CameraWorker.exe"),
        "--camera",
        "0",
        "--model",
        str(model.resolve()),
    ]


@pytest.mark.parametrize("camera", [-1, 11, True, "0"])
def test_invalid_camera_configuration(camera):
    with pytest.raises(ValueError):
        worker_command(camera, Path("unused"))


@pytest.fixture
def workers():
    opened = []

    def start(code):
        worker = CameraWorker(0, Path("unused"))
        worker.command = [sys.executable, "-u", "-c", code]
        worker.start()
        opened.append(worker)
        return worker

    yield start
    for worker in opened:
        worker.close()


def await_result(worker):
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        reply = worker.poll()
        if reply is not None:
            return reply
        time.sleep(0.01)
    pytest.fail("Worker response timed out")


def test_real_child_ipc_and_graceful_close(workers):
    worker = workers(
        "import sys,time; from gaze_mouse.camera_protocol import encode_message; "
        "from gaze_mouse.core import FrameObservation; "
        "sys.stdout.buffer.write(encode_message('observation',FrameObservation(time.monotonic(),0))); "
        "sys.stdout.buffer.flush(); sys.stdin.buffer.read(1)"
    )
    kind, value = await_result(worker)
    assert kind == "observation" and value.confidence == 0 and not value.features
    assert worker.is_alive()
    worker.close()
    assert not worker.is_alive() and worker.process.returncode == 0


def test_parent_monitor_does_not_block_native_import_and_observes_eof(workers):
    worker = workers(
        "import sys,time,threading; from gaze_mouse.camera_host import watch_parent; "
        "from gaze_mouse.camera_protocol import encode_message; "
        "from gaze_mouse.core import FrameObservation; stop=threading.Event(); "
        "threading.Thread(target=watch_parent,args=(stop,),daemon=True).start(); "
        "import numpy; "
        "sys.stdout.buffer.write(encode_message('observation',FrameObservation(time.monotonic(),0))); "
        "sys.stdout.buffer.flush(); stop.wait(5); assert stop.is_set()"
    )
    kind, value = await_result(worker)
    assert kind == "observation" and value.confidence == 0
    worker.close()
    assert worker.process.returncode == 0


@pytest.mark.parametrize("offset", [-10, 10])
def test_old_or_future_sample_cannot_authorize_input(workers, offset):
    wire = encode_message("observation", observation(time.monotonic() + offset))
    worker = workers(
        f"import sys; sys.stdout.buffer.write({wire!r}); sys.stdout.buffer.flush(); sys.stdin.read()"
    )
    kind, value = await_result(worker)
    assert kind == "observation" and value.confidence == 0 and value.features == ()


@pytest.mark.parametrize(
    "wire", [b"garbage\n", b"x" * (MAX_MESSAGE_BYTES + 2), b"[" * 1500 + b"\n"]
)
def test_invalid_child_data_terminates_worker_without_input(workers, wire):
    worker = workers(
        f"import sys; sys.stdout.buffer.write({wire!r}); sys.stdout.buffer.flush(); sys.stdin.read()"
    )
    assert await_result(worker) == ("error", ERRORS["protocol_failed"])
    worker.process.wait(timeout=2)
    assert not worker.is_alive()


def test_error_overrides_previously_queued_observation(workers):
    wire = encode_message("observation", observation(time.monotonic()))
    wire += encode_message("error", "camera_failed")
    worker = workers(
        f"import sys; sys.stdout.buffer.write({wire!r}); sys.stdout.buffer.flush(); sys.stdin.read()"
    )
    worker.reader.join(timeout=3)
    assert worker.poll() == ("error", ERRORS["camera_failed"])


def test_repeated_timestamp_is_protocol_failure(workers):
    wire = encode_message("observation", observation(time.monotonic())) * 2
    worker = workers(
        f"import sys; sys.stdout.buffer.write({wire!r}); sys.stdout.buffer.flush(); sys.stdin.read()"
    )
    worker.reader.join(timeout=3)
    assert worker.poll() == ("error", ERRORS["protocol_failed"])


def test_unexpected_child_exit_is_an_error(workers):
    worker = workers("raise SystemExit(2)")
    assert await_result(worker) == ("error", ERRORS["camera_failed"])


def test_silent_child_has_bounded_startup_deadline(workers):
    worker = workers("import sys; sys.stdin.read()")
    worker.started_at -= 11
    assert worker.poll() == ("error", ERRORS["startup_timeout"])
    worker.process.wait(timeout=2)
    assert not worker.is_alive()


def test_missing_worker_does_not_crash_ui(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "GazeMouse.exe"))
    worker = CameraWorker(0, tmp_path / "unused")
    worker.start()
    assert worker.poll() == ("error", ERRORS["worker_missing"])
    worker.close()


def test_lifetime_guard_failure_never_falls_back_to_unguarded_process(monkeypatch):
    def fail_guard(*args):
        raise OSError("guard_setup_failed")

    def unsafe_launch(*args, **kwargs):
        pytest.fail("A failed Windows guard must not launch via ordinary Popen")

    monkeypatch.setattr("gaze_mouse.camera_worker.WindowsCameraProcess", fail_guard)
    monkeypatch.setattr(subprocess, "Popen", unsafe_launch)
    worker = CameraWorker(0, Path("unused"))
    worker.start()
    assert worker.poll() == ("error", ERRORS["lifetime_guard_failed"])
    assert worker.process is None and worker.reader is None
    worker.close()


def test_reader_start_failure_closes_its_owned_child_without_leaving_an_orphan(
    workers, monkeypatch
):
    real_thread = threading.Thread

    def fail_start():
        raise RuntimeError("thread_unavailable")

    def thread(*args, **kwargs):
        if kwargs.get("name") == "camera-ipc":
            return SimpleNamespace(start=fail_start)
        return real_thread(*args, **kwargs)

    monkeypatch.setattr("gaze_mouse.camera_worker.threading.Thread", thread)
    worker = workers("import time; time.sleep(30)")
    assert worker.poll() == ("error", ERRORS["lifetime_guard_failed"])
    assert not worker.is_alive() and worker.reader is None
    assert worker.process.stdin.closed and worker.process.stdout.closed


def test_a_stalled_stream_stops_worker_after_first_valid_packet(workers):
    worker = workers(
        "import sys,time; from gaze_mouse.camera_protocol import encode_message; "
        "from gaze_mouse.core import FrameObservation; "
        "sys.stdout.buffer.write(encode_message('observation',FrameObservation(time.monotonic(),0))); "
        "sys.stdout.buffer.flush(); sys.stdin.buffer.read(1)"
    )
    assert await_result(worker)[0] == "observation"
    worker.last_received_at -= 2
    assert worker.poll() == ("error", ERRORS["stream_timeout"])
    worker.process.wait(2)
    assert not worker.is_alive()


@pytest.mark.parametrize("age", [-0.01, 0.25, 1])
def test_queued_observation_cannot_regain_confidence_after_delay(monkeypatch, age):
    worker = CameraWorker(0, Path("unused"))
    worker.mailbox.put(("observation", observation(10)))
    monkeypatch.setattr("gaze_mouse.camera_worker.time.monotonic", lambda: 10 + age)
    assert worker.poll() == ("observation", FrameObservation(10 + age, 0))
    worker.close()


def test_fresh_queued_observation_preserves_all_numeric_features(monkeypatch):
    worker = CameraWorker(0, Path("unused"))
    worker.mailbox.put(("observation", observation(10)))
    monkeypatch.setattr("gaze_mouse.camera_worker.time.monotonic", lambda: 10.1)
    assert worker.poll() == ("observation", observation(10))
    worker.close()


def test_exit_query_failure_still_closes_owned_job_and_reader(monkeypatch):
    import io

    calls = []

    class GuardedProcess:
        stdin = io.BytesIO()
        stdout = io.BytesIO()
        closed = False

        def wait(self, timeout):
            raise OSError("exit_query_failed")

        def close(self):
            calls.append("job_closed")

    monkeypatch.setattr("gaze_mouse.camera_worker.WindowsCameraProcess", GuardedProcess)
    worker = CameraWorker(0, Path("unused"))
    worker.process = GuardedProcess()
    worker.reader = SimpleNamespace(join=lambda timeout: calls.append("reader_joined"))
    with pytest.raises(OSError, match="exit_query_failed"):
        worker.close()
    assert calls == ["job_closed", "reader_joined"]
    assert worker.process.stdin.closed and worker.process.stdout.closed


@pytest.mark.parametrize(
    "wire",
    [
        b'{"v":1,"v":1,"kind":"error","value":"privacy_blocked"}\n',
        b'{"v":1,"kind":"error","value":"privacy_blocked","value":"camera_failed"}\n',
        encode_message("observation", observation()).replace(
            b'"confidence": 1', b'"confidence": 0, "confidence": 1'
        ),
    ],
)
def test_duplicate_ipc_fields_cannot_override_safety_decisions(wire):
    with pytest.raises(ValueError, match="duplicate_fields"):
        decode_message(wire)


def test_enabled_child_rejects_unisolated_capture_or_stops_when_parent_closes():
    result = subprocess.run(
        [sys.executable, "-m", "gaze_mouse.camera_host", "--camera", "0", "--model", "unused"],
        input=b"",
        capture_output=True,
        timeout=5,
        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
    )
    assert result.returncode == 0
    # Closed stdin can cancel the child before it reports the isolation rejection.
    assert not result.stdout or decode_message(result.stdout) == ("error", ERRORS["camera_failed"])


def test_cannot_encode_nonfinite_observation():
    with pytest.raises(ValueError):
        encode_message("observation", replace(observation(), timestamp=float("nan")))


@pytest.mark.parametrize("enabled", [False, True])
def test_startup_diagnostic_is_opt_in_and_keeps_stdout_protocol_clean(monkeypatch, capsys, enabled):
    from gaze_mouse import camera_host

    monkeypatch.setattr(sys, "argv", ["worker", "--startup-timing"] if enabled else ["worker"])
    monkeypatch.setattr(camera_host.time, "monotonic", lambda: 12.5)
    camera_host.startup_stage("main_ready")
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == ("GAZE_STARTUP main_ready 12.500000\n" if enabled else "")


def test_synthetic_initial_eof_skips_native_initialization():
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "gaze_mouse.camera_host",
            "--camera",
            "0",
            "--model",
            "unused",
            "--synthetic",
            "--startup-timing",
        ],
        input=b"",
        capture_output=True,
        timeout=5,
        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
    )
    assert result.returncode == 0 and result.stdout == b""
    assert b"cancelled_before_import" in result.stderr
    assert b"imports_begin" not in result.stderr
    assert b"detector_begin" not in result.stderr


def test_cancelled_synthetic_check_never_imports_native_libraries(monkeypatch):
    import builtins
    import threading

    from gaze_mouse.camera_host import synthetic_check

    original_import = builtins.__import__

    def guarded_import(name, *args, **kwargs):
        if name in {"mediapipe", "numpy"}:
            pytest.fail("Cancelled initialization must not load native libraries")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded_import)
    stop = threading.Event()
    stop.set()
    synthetic_check("unused", None, stop)


def test_cancellation_during_import_skips_detector_creation(monkeypatch):
    import builtins
    import threading

    from gaze_mouse.camera_host import synthetic_check
    from gaze_mouse.windows_isolation import AppContainerPolicy

    stop = threading.Event()
    original_import = builtins.__import__

    def cancel_during_import(name, *args, **kwargs):
        if name == "mediapipe":
            stop.set()
            return SimpleNamespace()  # Any attempted access to tasks/detector would fail.
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", cancel_during_import)
    monkeypatch.setattr(AppContainerPolicy, "verify_current_process", lambda self: None)
    synthetic_check("unused", None, stop, isolation=AppContainerPolicy("S-1-15-2-123"))


def test_synthetic_native_initialization_requires_verified_isolation(monkeypatch):
    import builtins

    from gaze_mouse.camera_host import synthetic_check
    from gaze_mouse.windows_isolation import AppContainerPolicy, IsolationError

    original_import = builtins.__import__

    def guard(name, *args, **kwargs):
        if name in {"mediapipe", "cv2"}:
            pytest.fail("Unverified native inference must not start")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guard)
    with pytest.raises(IsolationError, match="synthetic_requires_appcontainer"):
        synthetic_check("unused", None, threading.Event())

    def reject(self):
        raise IsolationError("wrong_token")

    monkeypatch.setattr(AppContainerPolicy, "verify_current_process", reject)
    with pytest.raises(IsolationError, match="wrong_token"):
        synthetic_check(
            "unused", None, threading.Event(), isolation=AppContainerPolicy("S-1-15-2-123")
        )
