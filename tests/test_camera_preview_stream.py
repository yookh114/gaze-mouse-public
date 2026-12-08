import io
import os
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from gaze_mouse import camera_host, camera_worker
from gaze_mouse.camera_preview import encode_preview
from gaze_mouse.camera_protocol import ERRORS, PREVIEW_ACK, PREVIEW_REQUEST
from gaze_mouse.camera_worker import CameraWorker, worker_command
from gaze_mouse.windows_protection_runtime import ProtectedRuntime, ProtectionRuntimeError


def test_preview_does_not_refresh_gaze_heartbeat_or_enter_observation_mailbox(
    monkeypatch, preview_frame
):
    monkeypatch.setattr(camera_worker, "time", SimpleNamespace(monotonic=lambda: 10))
    worker = CameraWorker(0, Path("unused"), preview=True)
    worker._preview_pending = True
    seen = []
    calls = []

    def read(limit):
        calls.append(limit)
        if len(calls) == 1:
            return encode_preview(preview_frame)
        seen.append(worker.poll_preview())
        assert worker.last_received_at is None and worker.last_timestamp == -1
        assert worker.mailbox.empty()
        worker.closing.set()
        return b""

    worker.process = SimpleNamespace(stdout=SimpleNamespace(readline=read))
    worker._read()
    assert seen == [preview_frame] and worker.failure is None
    assert worker.poll_preview() is None


@pytest.mark.parametrize("preview_enabled", [False, True])
def test_unsolicited_worker_preview_fails_closed_without_request(preview_frame, preview_enabled):
    worker = CameraWorker(0, Path("unused"), preview=preview_enabled)
    terminated = []
    worker.process = SimpleNamespace(
        stdout=SimpleNamespace(readline=lambda limit: encode_preview(preview_frame)),
        poll=lambda: None,
        terminate=lambda: terminated.append(True),
    )
    worker._read()
    assert worker.failure == ERRORS["protocol_failed"]
    assert terminated == [True] and worker.poll_preview() is None and worker.mailbox.empty()


def test_preview_cannot_be_enabled_in_synthetic_diagnostics():
    with pytest.raises(ValueError, match="invalid_local_preview_mode"):
        worker_command(0, Path("unused"), synthetic=True, preview=True)
    assert "--preview-on-request" not in worker_command(0, Path("unused"))
    assert worker_command(0, Path("unused"), preview=True)[-1] == "--preview-on-request"


def test_worker_limits_outstanding_requests_even_when_encoder_returns_no_jpeg():
    worker = CameraWorker(0, Path("unused"), preview=True)
    worker.last_received_at = 10.0
    stdin = io.BytesIO()
    worker.process = SimpleNamespace(stdin=stdin, poll=lambda: None)
    worker.request_preview()
    worker.request_preview()
    assert stdin.getvalue() == PREVIEW_REQUEST

    def responses():
        yield PREVIEW_ACK
        worker.request_preview()
        assert stdin.getvalue() == PREVIEW_REQUEST * 2
        worker.closing.set()
        yield b""

    replies = responses()
    worker.process.stdout = SimpleNamespace(readline=lambda size: next(replies))
    worker._read()
    assert worker.failure is None and worker.last_received_at == 10 and worker.mailbox.empty()


@pytest.mark.parametrize("bad_input", [None, b"X", PREVIEW_REQUEST * 2])
def test_parent_pipe_stops_on_eof_or_unexpected_bytes(monkeypatch, bad_input):
    read_fd, write_fd = os.pipe()
    request = threading.Event()
    with os.fdopen(read_fd, "rb") as reader, os.fdopen(write_fd, "wb", buffering=0) as writer:
        monkeypatch.setattr(sys, "stdin", reader)
        probe = camera_host.parent_pipe_probe(request)
        assert not probe() and not request.is_set()
        writer.write(PREVIEW_REQUEST)
        assert not probe() and request.is_set()
        request.clear()
        assert not probe()
        if bad_input is None:
            writer.close()
        else:
            writer.write(bad_input)
        assert probe() and not request.is_set()


@pytest.mark.parametrize(
    "capability,expected", [(None, False), (0, False), (1, True), (True, None), ("1", None)]
)
def test_preview_capability_is_read_only_from_open_protected_runtime(
    tmp_path, capability, expected
):
    import json

    runtime = ProtectedRuntime.__new__(ProtectedRuntime)
    runtime.directory, runtime._opened = tmp_path, True
    if capability is not None:
        (tmp_path / "PROTECTION-BUILD.json").write_text(
            json.dumps({"camera_preview_protocol": capability})
        )
    if expected is None:
        with pytest.raises(ProtectionRuntimeError, match="manifest_invalid"):
            runtime.supports_camera_preview()
    else:
        assert runtime.supports_camera_preview() is expected
    runtime._opened = False
    with pytest.raises(ProtectionRuntimeError, match="not_open"):
        runtime.supports_camera_preview()
