import json
import threading
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from gaze_mouse import protection_session as session_module
from gaze_mouse.benchmark import TargetingMethod
from gaze_mouse.camera_preview import encode_preview
from gaze_mouse.camera_protocol import ERRORS, encode_message
from gaze_mouse.camera_session import CameraPurpose, CameraState
from gaze_mouse.core import CameraPipelineSample, FrameObservation
from gaze_mouse.performance import PerformanceBackend, PerformanceRecorder
from gaze_mouse.protection_protocol import ProtectionCommand, decode_request


@pytest.fixture
def model(monkeypatch):
    events, faults = [], {}
    session = session_module.ProtectedCameraSession(
        2, Path("untrusted/package"), Path("untrusted/work"), policy_consent=True
    )
    session._cancel.wait = lambda seconds: True
    request = None

    def write(encoded, **kwargs):
        nonlocal request
        request = decode_request(encoded)
        events.append(request.command)
        assert b"untrusted" not in encoded

    def read(**kwargs):
        stopping = request.command in (ProtectionCommand.STOP, ProtectionCommand.RETRY_CLEANUP)
        pending = faults.get("pending") and request.command is not ProtectionCommand.START
        if request.command is ProtectionCommand.RETRY_CLEANUP and not faults.get("retry_pending"):
            faults["pending"] = pending = False
        if faults.get("disconnect") and not stopping:
            raise OSError("Disconnected")
        observation = faults.get("observation") or FrameObservation(time.monotonic(), 1, (0.1,) * 8)
        stop_result = None
        if stopping and faults.get("stop_result"):
            kind = faults["stop_result"]
            stop_result = json.loads(
                encode_message(kind, "camera_failed" if kind == "error" else observation)
            )
        return json.dumps(
            {
                "v": 1,
                "session": request.session,
                "sequence": request.sequence + (1 if faults.get("stale") else 0),
                "state": "cleanup_pending"
                if pending
                else faults.get("stop_state", "closed")
                if stopping
                else "running",
                "cleanup_complete": stopping and not pending,
                "result": json.loads(encode_message("error", "isolation_cleanup_failed"))
                if pending
                else json.loads(encode_preview(faults["preview_frame"]))
                if request.command is ProtectionCommand.PREVIEW
                else stop_result
                if stopping
                else json.loads(encode_message("observation", observation)),
            }
        ).encode()

    def start(session_id, **kwargs):
        assert kwargs == {"elevation_consent": True}
        events.append("launch")
        if faults.get("cancel"):
            session.close()

    def close():
        events.append("launch_close")
        if faults.get("close"):
            raise RuntimeError("Cleanup uncertain")

    launch = SimpleNamespace(
        preview_available=False,
        start=start,
        close=close,
        peer=SimpleNamespace(pid=42, verify=lambda pid: None),
        connection=SimpleNamespace(read=read, write=write),
    )
    monkeypatch.setattr(session_module, "ProtectionLaunch", lambda: launch)
    yield SimpleNamespace(session=session, events=events, faults=faults, launch=launch)
    session.abandon_cleanup()
    assert session.wait(3), "Mock protection thread must stop"


def wait_for_state(session, state):
    deadline = time.monotonic() + 2
    while session.state is not state and time.monotonic() < deadline:
        threading.Event().wait(0.005)
    assert session.state is state


def run_background(model):
    model.session._state = CameraState.PREPARING
    model.session._thread = threading.Thread(target=model.session._run)
    model.session._thread.start()


def test_protected_reader_counts_callback_latency_and_keeps_low_confidence_unusable(model):
    meter = PerformanceRecorder(PerformanceBackend.PREVIEW, TargetingMethod.DIRECT, duration=1)
    now = time.monotonic()
    meter.start(now - 0.1)
    model.session.performance = meter
    model.faults["observation"] = FrameObservation(
        now - 0.04, 0.5, (0.1,) * 8, pipeline=CameraPipelineSample(8, 6, now - 0.02)
    )
    model.session._run()
    report = meter.report(time.monotonic())
    assert report["received_observations"] == 1 and report["usable_received_observations"] == 0
    assert report["camera_pipeline"]["capture_timestamp_to_callback"]["median_ms"] == 20
    assert report["camera_pipeline"]["completed_rate_hz"] is None


def test_authenticated_pending_channel_waits_for_explicit_retry_without_restarting(model):
    model.faults["pending"] = True
    run_background(model)
    wait_for_state(model.session, CameraState.CLEANUP_PENDING)
    assert not model.session.wait(0) and model.session.poll() is None
    assert model.session.diagnostics()["cleanup_owner_retained"]
    assert "launch_close" not in model.events
    model.session.retry_cleanup()
    assert model.session.wait(2)
    assert model.events.count("launch") == model.events.count(ProtectionCommand.START) == 1
    assert model.events.count(ProtectionCommand.STOP) == 1
    assert model.events.count(ProtectionCommand.RETRY_CLEANUP) == 1
    assert model.events[-1] == "launch_close"
    assert not model.session.diagnostics()["cleanup_owner_retained"]


def test_retry_failure_never_repeats_automatically_and_app_exit_only_disconnects(model):
    model.faults.update(pending=True, retry_pending=True)
    run_background(model)
    wait_for_state(model.session, CameraState.CLEANUP_PENDING)
    model.session.retry_cleanup()
    wait_for_state(model.session, CameraState.CLEANUP_PENDING)
    assert model.events.count(ProtectionCommand.RETRY_CLEANUP) == 1
    model.session.abandon_cleanup()
    assert model.session.wait(2)
    assert model.events.count(ProtectionCommand.RETRY_CLEANUP) == 1
    assert model.events[-1] == "launch_close"
    assert model.session.diagnostics()["cleanup_owner_retained"]


@pytest.mark.parametrize("fault", ["stale", "peer"])
def test_pending_retry_revalidates_binding_and_peer_without_fallback_or_new_helper(model, fault):
    model.faults["pending"] = True
    run_background(model)
    wait_for_state(model.session, CameraState.CLEANUP_PENDING)
    if fault == "stale":
        model.faults["stale"] = True
    else:

        def reject(pid):
            raise OSError("Peer changed")

        model.launch.peer.verify = reject
    model.session.retry_cleanup()
    assert model.session.wait(2) and model.session.state is CameraState.FAILED
    assert model.session.diagnostics()["cleanup_owner_retained"]
    assert model.events.count("launch") == model.events.count(ProtectionCommand.START) == 1
    assert model.events.count(ProtectionCommand.RETRY_CLEANUP) == (fault == "stale")
    assert model.events[-1] == "launch_close"


def test_pending_heartbeat_does_not_trigger_retry_or_repeat_stop(model):
    model.faults["pending"] = True
    run_background(model)
    wait_for_state(model.session, CameraState.CLEANUP_PENDING)
    deadline = time.monotonic() + 2
    while ProtectionCommand.POLL not in model.events and time.monotonic() < deadline:
        threading.Event().wait(0.005)
    assert ProtectionCommand.POLL in model.events
    assert ProtectionCommand.RETRY_CLEANUP not in model.events
    assert model.events.count(ProtectionCommand.STOP) == 1
    assert model.session.state is CameraState.CLEANUP_PENDING


def test_gui_uses_remote_owner_and_confirms_stop_before_finishing(model):
    model.session._run()
    assert model.events == [
        "launch",
        ProtectionCommand.START,
        ProtectionCommand.STOP,
        "launch_close",
    ]
    assert model.session.state is CameraState.CLOSED and model.session._done.is_set()
    assert model.session.diagnostics() == {
        "check_kind": "protected-camera-session",
        "helper_started": True,
        "cleanup_owner_retained": False,
        "network_privacy_verified": False,
        "camera_opened": True,
        "preview_available": False,
    }


def test_preview_is_local_latest_only_and_discarded_on_stop(model, preview_frame, monkeypatch):
    now = time.monotonic() - 0.2
    monkeypatch.setattr(session_module, "time", SimpleNamespace(monotonic=lambda: now))
    model.session._state = CameraState.PREPARING
    assert model.session.poll_preview() is None
    frame = replace(preview_frame, timestamp=now + 0.05)
    model.faults["preview_frame"] = frame
    model.launch.preview_available = True
    seen = []
    model.session._cancel.wait = lambda seconds: seen.append(model.session.poll_preview()) or True
    model.session._run()
    assert seen == [frame]
    assert model.events == [
        "launch",
        ProtectionCommand.START,
        ProtectionCommand.PREVIEW,
        ProtectionCommand.STOP,
        "launch_close",
    ]
    assert model.session.poll_preview() is None
    assert "jpeg" not in json.dumps(model.session.diagnostics())


def test_hidden_preview_does_not_request_jpeg_from_helper(model):
    model.launch.preview_available = True
    model.session._run()
    assert model.session.state is CameraState.CLOSED
    assert ProtectionCommand.PREVIEW not in model.events


def test_preview_request_cadence_leaves_small_observation_polls_running(
    model, preview_frame, monkeypatch
):
    now = [time.monotonic() - 0.4]
    monkeypatch.setattr(session_module, "time", SimpleNamespace(monotonic=lambda: now[0]))
    model.launch.preview_available = True
    model.session._state = CameraState.PREPARING
    model.session.poll_preview()
    model.faults["preview_frame"] = replace(preview_frame, timestamp=now[0] + 0.01)
    steps = 0

    def wait(_):
        nonlocal steps
        steps += 1
        now[0] += 0.02
        return steps == 10

    model.session._cancel.wait = wait
    model.session._run()
    assert model.events.count(ProtectionCommand.POLL) == 9
    assert model.events.count(ProtectionCommand.PREVIEW) == 2
    assert model.session.state is CameraState.CLOSED


@pytest.mark.parametrize("hide_during_request", [False, True])
def test_old_frames_and_responses_after_hiding_are_discarded(
    model, preview_frame, monkeypatch, hide_during_request
):
    now = time.monotonic() - 0.3
    monkeypatch.setattr(session_module, "time", SimpleNamespace(monotonic=lambda: now))
    model.launch.preview_available = True
    model.session._state = CameraState.PREPARING
    model.session.poll_preview()
    frame_time = now + 0.01 if hide_during_request else now - 0.05
    model.faults["preview_frame"] = replace(preview_frame, timestamp=frame_time)
    original_read = model.launch.connection.read

    def read(**kw):
        if hide_during_request and model.events[-1] is ProtectionCommand.PREVIEW:
            model.session.discard_preview()
        return original_read(**kw)

    model.launch.connection.read = read
    seen = []
    model.session._cancel.wait = lambda seconds: seen.append(model.session.poll_preview()) or True
    model.session._run()
    assert seen == [None]
    assert model.events.count(ProtectionCommand.PREVIEW) == 1


def test_cancellation_during_uac_never_sends_start(model):
    model.faults["cancel"] = True
    model.session._run()
    assert model.events == ["launch", "launch_close"]
    assert model.session.state is CameraState.CLOSED


@pytest.mark.parametrize("fault", ["stale", "disconnect", "close"])
def test_bad_reply_or_uncertain_exit_retains_owner_and_never_claims_cleanup(model, fault):
    model.faults[fault] = True
    model.session._run()
    assert model.session.state is CameraState.FAILED
    assert model.session.poll() == ("error", ERRORS["isolation_cleanup_failed"])
    assert model.session._retained_worker is model.launch
    assert model.session.diagnostics()["cleanup_owner_retained"]


@pytest.mark.parametrize("state", ["idle", "preparing", "running", "stopping"])
def test_gui_rejects_nonterminal_stop_and_still_disconnects_without_replaying(model, state):
    model.faults["stop_state"] = state
    model.session._run()
    assert model.session.state is CameraState.FAILED
    assert model.session.poll() == ("error", ERRORS["isolation_cleanup_failed"])
    assert model.session._retained_worker is model.launch
    assert model.events == [
        "launch",
        ProtectionCommand.START,
        ProtectionCommand.STOP,
        "launch_close",
    ]


@pytest.mark.parametrize("result", [None, "error"])
def test_gui_preserves_stop_failure_even_when_remote_cleanup_is_confirmed(model, result):
    model.faults.update(stop_state="failed", stop_result=result)
    model.session._run()
    assert model.session.state is CameraState.FAILED
    assert model.session.poll() == (
        "error",
        ERRORS["camera_failed" if result else "isolation_failed"],
    )
    assert model.session._retained_worker is None
    assert not model.session.diagnostics()["cleanup_owner_retained"]
    assert model.events[-2:] == [ProtectionCommand.STOP, "launch_close"]


@pytest.mark.parametrize("state,result", [("closed", "error"), ("failed", "observation")])
def test_gui_never_accepts_inconsistent_stop_content(model, state, result):
    model.faults.update(stop_state=state, stop_result=result)
    model.session._run()
    assert model.session.state is CameraState.FAILED
    assert model.session.poll() == ("error", ERRORS["isolation_cleanup_failed"])
    assert model.session._retained_worker is model.launch
    assert model.events[-1] == "launch_close"


def test_gui_capture_gate_denies_before_helper_or_uac(monkeypatch):
    monkeypatch.setattr("gaze_mouse.tracking.CAMERA_PRIVACY_BLOCK", ERRORS["privacy_blocked"])
    monkeypatch.setattr(session_module, "ProtectionLaunch", lambda: pytest.fail("No helper"))
    session = session_module.ProtectedCameraSession(0, Path("."), Path("."), policy_consent=True)
    session.start()
    assert session.state is CameraState.FAILED and session.wait(0)
    assert session.poll() == ("error", ERRORS["privacy_blocked"])


def test_diagnostics_cannot_be_upgraded_to_capture_via_protected_gui_session():
    session = session_module.ProtectedCameraSession(
        0, Path("."), Path("."), purpose=CameraPurpose.SYNTHETIC_CHECK
    )
    with pytest.raises(ValueError, match="capture_purpose"):
        session.start()
