import json
import subprocess
import sys
from pathlib import Path

import pytest

from gaze_mouse import app, worker_lifecycle
from gaze_mouse.camera_session import CameraState


@pytest.fixture
def checker(monkeypatch):
    monkeypatch.setattr("gaze_mouse.tracking.CAMERA_PRIVACY_BLOCK", "explicit-test-block")
    report = {
        "worker_guard_available": True,
        "appcontainer_token_verified": True,
        "privacy_block_observed": True,
        "worker_stopped": True,
        "pipes_closed": True,
        "profile_created": True,
        "profile_removed": True,
        "test_acl_removed": True,
        "cleanup_observation": {"status": "no_residue_observed"},
        "network_privacy_verified": False,
    }
    events = []
    waits = [True]

    class Session:
        state = CameraState.CLOSED

        def __init__(self, camera, package, work, *, purpose):
            events.append(("construct", camera, package, work, purpose.value))

        def start(self):
            events.append("start")

        def wait(self, timeout):
            events.append(("wait", timeout))
            return waits.pop(0)

        def close(self):
            events.append("close")

        def diagnostics(self):
            return report.copy()

    monkeypatch.setattr(worker_lifecycle, "CameraSession", Session)
    return report, events, waits


def test_check_requires_full_lifecycle_and_never_claims_capture_or_network_approval(checker):
    original, events, _ = checker
    result = worker_lifecycle.check_blocked_session(Path("package"), Path("work"))
    assert result == {
        **original,
        "check_kind": "isolated-blocked-session-lifecycle",
        "camera_capture_authorized": False,
        "camera_opened": False,
        "mediapipe_inference_requested": False,
        "network_probe_requested": False,
        "real_input_sent": False,
        "firewall_changed": False,
    }
    assert events == [
        ("construct", 0, Path("package"), Path("work"), "blocked-check"),
        "start",
        ("wait", 30),
        "close",
    ]


@pytest.mark.parametrize(
    "damage",
    [
        "worker_guard_available",
        "privacy_block_observed",
        "worker_stopped",
        "pipes_closed",
        "profile_removed",
        "test_acl_removed",
        "cleanup_observation",
    ],
)
def test_partial_evidence_never_passes(checker, damage):
    report, events, _ = checker
    report[damage] = {"status": "unknown"} if damage == "cleanup_observation" else False
    with pytest.raises(RuntimeError, match="lifecycle_check_failed"):
        worker_lifecycle.check_blocked_session(Path("package"), Path("work"))
    assert events[-1] == "close"


@pytest.mark.parametrize("cleanup_done", [True, False])
def test_timeout_requests_cleanup_but_does_not_turn_cancellation_into_success(
    checker, cleanup_done
):
    _, events, waits = checker
    waits[:] = [False, cleanup_done]
    with pytest.raises(RuntimeError, match="timed_out" if cleanup_done else "cleanup_pending"):
        worker_lifecycle.check_blocked_session(Path("package"), Path("work"))
    assert events[-3:] == ["close", ("wait", 20), "close"]


@pytest.mark.parametrize("reason", ["gate", "timeout"])
def test_invalid_check_denies_before_session_construction(checker, monkeypatch, reason):
    _, events, _ = checker
    if reason == "gate":
        monkeypatch.setattr("gaze_mouse.tracking.CAMERA_PRIVACY_BLOCK", "")
    with pytest.raises((RuntimeError, ValueError)):
        worker_lifecycle.check_blocked_session(
            Path("package"), Path("work"), timeout=0 if reason == "timeout" else 30
        )
    assert not events


@pytest.mark.parametrize(
    "options",
    [
        ["--camera-session-test"],
        ["--camera-session-test", "--allow-temporary-profile"],
        ["--allow-temporary-profile"],
        ["--camera-session-test", "--worker-guard-test"],
        ["--camera-session-test", "--self-test"],
        ["--camera-session-test", "--smoke-test"],
        ["--camera-session-test", "--isolation-sid", "S-1-15-2-123"],
    ],
)
def test_bad_cli_modes_never_create_profile_or_report(monkeypatch, tmp_path, options):
    monkeypatch.setattr(sys, "argv", ["gaze-mouse", *options])
    monkeypatch.setattr(
        worker_lifecycle, "check_blocked_session", lambda *args: pytest.fail("No system changes")
    )
    with pytest.raises(SystemExit) as error:
        app.main()
    assert error.value.code == 2 and not list(tmp_path.iterdir())


@pytest.mark.parametrize("existing", [True, False])
def test_cli_preserves_report_before_system_changes_or_writes_approved_metadata(
    monkeypatch, tmp_path, existing
):
    report = tmp_path / "result.json"
    if existing:
        report.write_text("keep original", encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "gaze-mouse",
            "--camera-session-test",
            "--allow-temporary-profile",
            "--data-dir",
            str(tmp_path / "work"),
            "--report",
            str(report),
        ],
    )
    calls = []

    def check(package, work):
        calls.append((package, work))
        assert work == tmp_path / "work/camera-isolation"
        return {"camera_capture_authorized": False, "network_privacy_verified": False}

    monkeypatch.setattr(worker_lifecycle, "check_blocked_session", check)
    if existing:
        with pytest.raises(SystemExit):
            app.main()
        assert not calls and report.read_text(encoding="utf-8") == "keep original"
    else:
        app.main()
        assert len(calls) == 1 and json.loads(report.read_text(encoding="utf-8")) == {
            "camera_capture_authorized": False,
            "network_privacy_verified": False,
        }


def test_real_cli_without_approval_exits_before_native_preparation(tmp_path):
    report = tmp_path / "report.json"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "gaze_mouse",
            "--camera-session-test",
            "--data-dir",
            str(tmp_path / "work"),
            "--report",
            str(report),
        ],
        capture_output=True,
        timeout=10,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    assert result.returncode == 2 and b"explicit approval" in result.stderr
    assert not report.exists() and not (tmp_path / "work").exists()
