import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from gaze_mouse import worker_lifecycle
from gaze_mouse.camera_protocol import ERRORS
from gaze_mouse.worker_lifecycle import check_blocked_worker


@pytest.fixture
def fake_worker(monkeypatch):
    monkeypatch.setattr("gaze_mouse.tracking.CAMERA_PRIVACY_BLOCK", ERRORS["privacy_blocked"])
    state = {"reply": ("error", ERRORS["privacy_blocked"]), "guard": True, "stopped": True}
    calls = []

    class Process:
        def __init__(self):
            self.stdin = SimpleNamespace(closed=False)
            self.stdout = SimpleNamespace(closed=False)

    class Worker:
        def __init__(self, camera, model):
            assert camera == 0 and model == Path("unused")
            self.process = Process() if state["guard"] else None
            calls.append("construct")

        def start(self):
            calls.append("start")

        def poll(self):
            return state["reply"]

        def close(self):
            calls.append("close")
            if self.process:
                self.process.stdin.closed = self.process.stdout.closed = True

        def is_alive(self):
            return not state["stopped"]

    monkeypatch.setattr(worker_lifecycle, "CameraWorker", Worker)
    monkeypatch.setattr(worker_lifecycle, "WindowsCameraProcess", Process)
    return state, calls


def test_guard_check_reports_lifetime_only_not_privacy_approval(fake_worker):
    _, calls = fake_worker
    assert check_blocked_worker(Path("unused")) == {
        "check_kind": "blocked-worker-lifecycle",
        "worker_guard_available": True,
        "privacy_block_observed": True,
        "worker_stopped": True,
        "pipes_closed": True,
        "camera_capture_authorized": False,
        "network_privacy_verified": False,
        "mediapipe_inference_requested": False,
        "real_input_sent": False,
    }
    assert calls == ["construct", "start", "close"]


@pytest.mark.parametrize("damage", ["reply", "guard", "stopped"])
def test_guard_check_requires_all_lifetime_evidence(fake_worker, damage):
    state, calls = fake_worker
    state[damage] = ("error", ERRORS["camera_failed"]) if damage == "reply" else False
    with pytest.raises(RuntimeError, match="blocked_worker_guard_check_failed"):
        check_blocked_worker(Path("unused"))
    assert calls[-1] == "close"


def test_removed_camera_gate_refuses_diagnostic_before_worker_construction(
    fake_worker, monkeypatch
):
    _, calls = fake_worker
    monkeypatch.setattr("gaze_mouse.tracking.CAMERA_PRIVACY_BLOCK", "")
    with pytest.raises(RuntimeError, match="requires_camera_privacy_block"):
        check_blocked_worker(Path("unused"))
    assert calls == []


@pytest.mark.parametrize("timeout", [0, 31, float("nan"), float("inf"), True])
def test_invalid_timeout_never_starts_worker(fake_worker, timeout):
    _, calls = fake_worker
    with pytest.raises(ValueError, match="invalid_guard_check_timeout"):
        check_blocked_worker(Path("unused"), timeout=timeout)
    assert calls == []


def test_guard_check_timeout_closes_worker_without_claiming_success(fake_worker, monkeypatch):
    state, calls = fake_worker
    state["reply"] = None
    clock = iter([0, 0.1, 11])
    monkeypatch.setattr(worker_lifecycle.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(worker_lifecycle.time, "sleep", lambda delay: None)
    with pytest.raises(RuntimeError, match="blocked_worker_guard_check_failed"):
        check_blocked_worker(Path("unused"))
    assert calls[-1] == "close"


def test_enabled_capture_refuses_legacy_blocked_guard_cli_before_native_work(tmp_path):
    report = tmp_path / "report.json"
    result = subprocess.run(
        [sys.executable, "-m", "gaze_mouse", "--worker-guard-test", "--report", str(report)],
        capture_output=True,
        timeout=15,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    assert result.returncode == 1
    assert b"worker_guard_check_requires_camera_privacy_block" in result.stderr
    assert not report.exists()


@pytest.mark.parametrize("mode", ["--self-test", "--smoke-test"])
def test_guard_cli_cannot_accidentally_select_inference_or_ui_mode(tmp_path, mode):
    report = tmp_path / "report.json"
    result = subprocess.run(
        [sys.executable, "-m", "gaze_mouse", "--worker-guard-test", mode, "--report", str(report)],
        capture_output=True,
        timeout=10,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    assert result.returncode == 2
    assert b"cannot be combined" in result.stderr
    assert not report.exists()


@pytest.mark.parametrize(
    "options",
    [
        ["--isolation-sid", "S-1-15-2-123"],
        ["--worker-guard-test", "--isolation-sid", "S-1-15-2-123"],
        ["--worker-guard-test", "--isolation-temp", "missing"],
        ["--worker-guard-test", "--isolated-runtime", "missing"],
        [
            "--isolation-sid",
            "S-1-15-2-123",
            "--isolation-temp",
            "missing",
            "--isolated-runtime",
            "missing",
        ],
    ],
)
def test_partial_or_normal_mode_isolation_options_refuse_before_launch(tmp_path, options):
    report = tmp_path / "report.json"
    result = subprocess.run(
        [sys.executable, "-m", "gaze_mouse", *options, "--report", str(report)],
        capture_output=True,
        timeout=10,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    assert result.returncode == 2
    assert b"required together" in result.stderr
    assert not report.exists()


def test_guard_report_does_not_overwrite_existing_file(tmp_path):
    report = tmp_path / "report.json"
    report.write_text("preserve this", encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-m", "gaze_mouse", "--worker-guard-test", "--report", str(report)],
        capture_output=True,
        timeout=15,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    assert result.returncode != 0
    assert report.read_text(encoding="utf-8") == "preserve this"
