import json
import queue
import threading
import time
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from gaze_mouse import camera_session
from gaze_mouse.benchmark import TargetingMethod
from gaze_mouse.camera_protocol import ERRORS
from gaze_mouse.camera_session import (
    CAPTURE_CONSENT_REQUIRED,
    CameraPurpose,
    CameraSession,
    CameraState,
)
from gaze_mouse.core import FrameObservation
from gaze_mouse.isolation_workspace import PreparationCancelled
from gaze_mouse.performance import PerformanceBackend, PerformanceRecorder
from gaze_mouse.windows_isolation import AppContainerPolicy, DeviceAccess


def test_helper_poll_requests_preview_only_during_active_preview_capture(tmp_path):
    session = CameraSession(0, tmp_path, tmp_path, preview=True)
    requests = []
    session._retained_worker = SimpleNamespace(request_preview=lambda: requests.append("preview"))
    assert session.poll_preview() is None
    assert requests == []
    session._state = CameraState.RUNNING
    assert session.poll_preview() is None and requests == ["preview"]
    session.close()
    assert session.poll_preview() is None and requests == ["preview"]


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    # Legacy blocked diagnostics explicitly model a closed gate, not the user's enabled default.
    monkeypatch.setattr("gaze_mouse.tracking.CAMERA_PRIVACY_BLOCK", ERRORS["privacy_blocked"])
    events = []
    replies = queue.Queue()
    preparing = threading.Event()
    allow_prepare = threading.Event()
    allow_prepare.set()
    running = threading.Event()
    faults = {"prepare": False, "close": False, "cleanup": False, "guard": True}
    directory = tmp_path / "owned-copy"
    directory.mkdir()

    class Process:
        def __init__(self):
            self.closed = False
            self.isolation_verified = faults["guard"]
            self.stdin = SimpleNamespace(closed=False)
            self.stdout = SimpleNamespace(closed=False)

    class Workspace:
        def __init__(self, package, work, *, device):
            assert isinstance(device, DeviceAccess)
            self.stage = "preparing"
            self.directory = directory
            self.report = {
                "profile_created": False,
                "profile_removed": False,
                "test_acl_removed": False,
            }
            self.retained = False
            self.device = device

        @contextmanager
        def prepared(self, *, cancellation):
            events.append("prepare")
            preparing.set()
            assert allow_prepare.wait(3)
            if cancellation.is_set():
                raise PreparationCancelled("cancelled")
            if faults["prepare"]:
                raise OSError("private-native-error-must-not-be-recorded")
            self.report["profile_created"] = True
            try:
                yield SimpleNamespace(
                    runtime=directory,
                    temporary=tmp_path,
                    policy=AppContainerPolicy("S-1-15-2-11-22-33-44-55-66-77", self.device),
                )
            finally:
                if not self.retained:
                    if faults.get("workspace_close"):
                        raise RuntimeError("workspace_cleanup_interrupted")
                    events.extend(["acl_removed", "profile_removed"])
                    self.report.update(profile_removed=True, test_acl_removed=True)
                self.report["cleanup_observation"] = {
                    "status": "residue_observed"
                    if faults["cleanup"] or self.retained
                    else "no_residue_observed"
                }

        def retain_for_review(self):
            if faults.get("retain"):
                raise RuntimeError("profile_retention_unconfirmed")
            self.retained = True
            self.stage = "worker_stop_unconfirmed"
            self.report["cleanup_deferred"] = True
            events.append("retain")

        def allow_removal_after_cleanup(self):
            assert self.retained
            self.retained = False
            self.report["cleanup_deferred"] = False
            events.append("release_profile")

        def cleanup_before_release(self):
            if self.report["profile_created"]:
                events.append("workspace_pre_release")
                if faults.get("pre_release"):
                    raise OSError("profile_cleanup_unconfirmed")

    class Worker:
        def __init__(
            self, camera, model, *, isolation, synthetic=False, performance=None, preview=False
        ):
            events.append("construct")
            assert camera == 0 and model == directory / "_internal/models/face_landmarker.task"
            self.process = Process()
            self.synthetic = synthetic
            self.performance = performance

        def start(self):
            events.append("start")
            running.set()

        def prepare_policy(self, engine, *, service_monitor):
            assert isinstance(service_monitor, ServiceMonitor)
            service_monitor.check()
            events.append("prepare_policy")
            if faults.get("policy_prepare"):
                raise RuntimeError("policy_preparation_failed")
            if faults.get("after_policy"):
                faults["after_policy"]()

        def activate_policy(self):
            events.append("activate_policy")
            assert not self.synthetic
            if faults.get("activation"):
                raise RuntimeError("policy_activation_failed")
            running.set()

        def policy_report(self):
            return {
                "cleanup_owner_retained": faults.get("policy_retained", False),
                "state": "failed"
                if faults.get("policy_failed")
                else "closed"
                if self.process.closed
                else "active",
            }

        def poll(self):
            try:
                return replies.get_nowait()
            except queue.Empty:
                return None

        def poll_preview(self):
            return None

        def close(self):
            events.append("worker_close")
            if faults.get("during_close"):
                faults["during_close"]()
            if faults["close"]:
                raise OSError("shutdown_unconfirmed")
            self.process.closed = self.process.stdin.closed = self.process.stdout.closed = True
            events.append("worker_stopped")

    class Codec:
        def __init__(self):
            events.append("codec_created")

        def close(self):
            events.append("codec_closed")
            if faults.get("codec_close"):
                raise RuntimeError("codec_cleanup_failed")

    class ServiceMonitor:
        def __init__(self):
            self.closed = False

        def start(self):
            events.append("service_monitor_started")
            if faults.get("service_start"):
                raise RuntimeError("service_monitor_start_failed")

        def check(self):
            assert not self.closed

        def close(self):
            events.append("service_monitor_closed")
            if faults.get("service_close"):
                raise RuntimeError("service_monitor_close_failed")
            self.closed = True

    class Journal:
        def __init__(self, path, codec):
            assert path == directory and isinstance(codec, Codec)
            events.append("journal_created")

    def policy_factory(plan, journal):
        assert plan.profile.device is DeviceAccess.WEBCAM and isinstance(journal, Journal)
        events.append("policy_factory")
        if faults.get("policy_factory"):
            raise RuntimeError("native_factory_blocked")
        return object()

    monkeypatch.setattr(camera_session, "IsolationWorkspace", Workspace)
    monkeypatch.setattr(camera_session, "CameraWorker", Worker)
    monkeypatch.setattr(camera_session, "WindowsCameraProcess", Process)
    monkeypatch.setattr(camera_session, "WindowsJournalCodec", Codec)
    monkeypatch.setattr(camera_session, "WindowsBfeMonitor", ServiceMonitor)
    monkeypatch.setattr(camera_session, "ProtectedPolicyJournal", Journal)
    monkeypatch.setattr(camera_session, "native_camera_policy", policy_factory)
    sessions = []

    def session(purpose=CameraPurpose.BLOCKED_CHECK, *, performance=None, policy_consent=False):
        value = CameraSession(
            0,
            tmp_path / "package",
            tmp_path / "work",
            purpose=purpose,
            performance=performance,
            policy_consent=policy_consent,
        )
        sessions.append(value)
        return value

    yield SimpleNamespace(
        session=session,
        events=events,
        replies=replies,
        faults=faults,
        preparing=preparing,
        allow_prepare=allow_prepare,
        running=running,
        directory=directory,
    )
    allow_prepare.set()
    for value in sessions:
        value.close()
        assert value.wait(4), "Test session must not leave a live thread"
        if (
            getattr(value, "_workspace_lease", None) is not None
            and not value._workspace_cleanup_failed
        ):
            faults.update(
                close=False,
                policy_failed=False,
                policy_retained=False,
                service_close=False,
                codec_close=False,
                during_close=None,
                pre_release=False,
            )
            value.retry_cleanup()


@pytest.mark.parametrize(
    "fault", ["close", "policy_retained", "policy_failed", "service_close", "codec_close"]
)
def test_explicit_retry_closes_actual_retained_owners_without_restarting_capture(
    runtime, monkeypatch, fault
):
    monkeypatch.setattr("gaze_mouse.tracking.CAMERA_PRIVACY_BLOCK", "")
    runtime.faults[fault] = True
    session = runtime.session(CameraPurpose.CAPTURE, policy_consent=True)
    session.start()
    assert runtime.running.wait(3)
    session.close()
    assert session.wait(3)
    initial_report = (runtime.directory / "session-report.json").read_bytes()
    assert session.diagnostics()["cleanup_owner_retained"]
    assert "acl_removed" not in runtime.events and "profile_removed" not in runtime.events
    if fault in {"close", "policy_retained", "policy_failed"}:
        assert "codec_closed" not in runtime.events
        assert "service_monitor_closed" not in runtime.events
    retained_worker = session._retained_worker
    runtime.faults[fault] = False
    before = len(runtime.events)
    session.retry_cleanup()
    assert session.wait(0) and session.state is CameraState.FAILED
    report = session.diagnostics()
    assert not report["cleanup_owner_retained"]
    assert report["worker_stopped"] and report["pipes_closed"]
    assert report["profile_removed"] and report["test_acl_removed"]
    assert report["cleanup_observation"] == {"status": "no_residue_observed"}
    assert report["cleanup_retry_attempts"] == 1 and report["cleanup_retry_complete"]
    assert not report["network_privacy_verified"]
    assert session._retained_worker is session._retained_service_monitor is None
    assert session._retained_codec is session._workspace_lease is None
    retry_events = runtime.events[before:]
    assert not {"construct", "start", "prepare_policy", "activate_policy"} & set(retry_events)
    if retained_worker is not None:
        assert retry_events.index("worker_stopped") < retry_events.index("service_monitor_closed")
    if fault != "codec_close":
        assert retry_events.index("service_monitor_closed") < retry_events.index("codec_closed")
    assert retry_events.index("codec_closed") < retry_events.index("acl_removed")
    assert retry_events.index("acl_removed") < retry_events.index("profile_removed")
    assert (runtime.directory / "session-report.json").read_bytes() == initial_report
    retry_report = json.loads(
        (runtime.directory / "session-cleanup-retry-1.json").read_text(encoding="utf-8")
    )
    assert retry_report == report
    with pytest.raises(RuntimeError, match="not_pending"):
        session.retry_cleanup()


def test_failed_retry_retains_same_policy_owners_and_writes_separate_attempt_evidence(
    runtime, monkeypatch
):
    monkeypatch.setattr("gaze_mouse.tracking.CAMERA_PRIVACY_BLOCK", "")
    runtime.faults["close"] = True
    session = runtime.session(CameraPurpose.CAPTURE, policy_consent=True)
    session.start()
    assert runtime.running.wait(3)
    session.close()
    assert session.wait(3)
    owners = session._retained_worker, session._retained_service_monitor, session._retained_codec
    with pytest.raises(RuntimeError, match="cleanup_pending"):
        session.retry_cleanup()
    assert owners == (
        session._retained_worker,
        session._retained_service_monitor,
        session._retained_codec,
    )
    assert not {"codec_closed", "acl_removed", "profile_removed"} & set(runtime.events)
    first = (runtime.directory / "session-cleanup-retry-1.json").read_bytes()
    assert json.loads(first)["cleanup_owner_retained"]
    runtime.faults["close"] = False
    session.retry_cleanup()
    assert (runtime.directory / "session-cleanup-retry-1.json").read_bytes() == first
    assert session.diagnostics()["cleanup_retry_attempts"] == 2
    assert session.diagnostics()["cleanup_retry_complete"]


def test_pre_release_failure_keeps_active_workspace_and_retry_does_not_stop_worker_twice(runtime):
    runtime.faults["pre_release"] = True
    runtime.replies.put(("error", ERRORS["privacy_blocked"]))
    session = runtime.session()
    session.start()
    assert session.wait(3) and session.state is CameraState.FAILED
    assert session._workspace_lease is not None and not session._workspace_cleanup_failed
    assert session._retained_worker is None and session.diagnostics()["worker_stopped"]
    assert session.diagnostics()["cleanup_owner_retained"]
    assert not {"acl_removed", "profile_removed"} & set(runtime.events)
    with pytest.raises(RuntimeError, match="cleanup_pending"):
        session.retry_cleanup()
    assert runtime.events.count("worker_close") == 1
    runtime.faults["pre_release"] = False
    session.retry_cleanup()
    report = session.diagnostics()
    assert not report["cleanup_owner_retained"] and report["profile_removed"]
    assert report["cleanup_retry_attempts"] == 2
    assert runtime.events.count("worker_close") == runtime.events.count("profile_removed") == 1


def test_retry_requires_stopped_session_and_does_not_acquire_resources(runtime):
    session = runtime.session()
    with pytest.raises(RuntimeError, match="not_pending"):
        session.retry_cleanup()
    assert not runtime.events
    session.start()
    assert runtime.running.wait(3)
    before = list(runtime.events)
    with pytest.raises(RuntimeError, match="not_pending"):
        session.retry_cleanup()
    assert runtime.events == before
    session.close()
    assert session.wait(3)
    with pytest.raises(RuntimeError, match="not_pending"):
        session.retry_cleanup()


def test_concurrent_retry_is_rejected_and_wait_remains_pending_until_cleanup_finishes(
    runtime, monkeypatch
):
    monkeypatch.setattr("gaze_mouse.tracking.CAMERA_PRIVACY_BLOCK", "")
    runtime.faults["close"] = True
    session = runtime.session(CameraPurpose.CAPTURE, policy_consent=True)
    session.start()
    assert runtime.running.wait(3)
    session.close()
    assert session.wait(3)
    entered, release = threading.Event(), threading.Event()

    def block_cleanup():
        entered.set()
        assert release.wait(3)

    runtime.faults.update(close=False, during_close=block_cleanup)
    errors = []

    def retry():
        try:
            session.retry_cleanup()
        except Exception as error:
            errors.append(error)

    retry_thread = threading.Thread(target=retry)
    retry_thread.start()
    try:
        assert entered.wait(2)
        assert session.state is CameraState.STOPPING and not session.wait(0)
        before = list(runtime.events)
        with pytest.raises(RuntimeError, match="retry_in_progress"):
            session.retry_cleanup()
        assert runtime.events == before
    finally:
        release.set()
        retry_thread.join(timeout=3)
    assert not retry_thread.is_alive() and errors == []
    assert session.wait(0) and not session.diagnostics()["cleanup_owner_retained"]


@pytest.mark.parametrize("failure", ["workspace_close", "retain", "cleanup"])
def test_consumed_or_unverifiable_workspace_cannot_be_replayed_as_success(runtime, failure):
    runtime.faults[failure] = True
    if failure == "retain":
        runtime.faults["close"] = True
    runtime.replies.put(("error", ERRORS["privacy_blocked"]))
    session = runtime.session()
    session.start()
    assert session.wait(3)
    assert session.state is CameraState.FAILED
    assert session.diagnostics()["cleanup_owner_retained"]
    before = list(runtime.events)
    with pytest.raises(RuntimeError, match="requires_review"):
        session.retry_cleanup()
    assert runtime.events == before
    if failure == "retain":
        # Test-only explicit shutdown of the held context after checking refusal.
        runtime.faults.update(close=False, retain=False)
        session._workspace_cleanup_failed = False
        session.retry_cleanup()


def test_existing_retry_evidence_is_not_overwritten_or_used_as_cleanup_authority(runtime):
    runtime.faults["close"] = True
    runtime.replies.put(("error", ERRORS["privacy_blocked"]))
    session = runtime.session()
    session.start()
    assert session.wait(3)
    evidence = runtime.directory / "session-cleanup-retry-1.json"
    evidence.write_bytes(b"preserve untrusted existing evidence")
    runtime.faults["close"] = False
    with pytest.raises(RuntimeError, match="cleanup_pending"):
        session.retry_cleanup()
    report = session.diagnostics()
    assert report["worker_stopped"] and report["profile_removed"]
    assert report["cleanup_owner_retained"] and not report["cleanup_retry_complete"]
    assert report["failure_stage"] == "session_report"
    assert evidence.read_bytes() == b"preserve untrusted existing evidence"
    before = list(runtime.events)
    with pytest.raises(RuntimeError, match="requires_review"):
        session.retry_cleanup()
    assert runtime.events == before


@pytest.mark.parametrize("policy_consent", [False, True])
def test_capture_privacy_gate_denies_before_staging_or_thread(runtime, policy_consent):
    session = runtime.session(CameraPurpose.CAPTURE, policy_consent=policy_consent)
    session.start()
    assert session.state is CameraState.FAILED
    assert session.poll() == ("error", ERRORS["privacy_blocked"])
    assert not session.is_alive() and session.wait(0)
    assert runtime.events == []


def test_capture_consent_defaults_to_denied_before_thread_or_staging(runtime, monkeypatch):
    monkeypatch.setattr("gaze_mouse.tracking.CAMERA_PRIVACY_BLOCK", "")
    session = CameraSession(0, runtime.directory / "package", runtime.directory / "work")
    session.start()
    assert session.state is CameraState.FAILED and session.wait(0) and not session.is_alive()
    assert session.poll() == ("error", CAPTURE_CONSENT_REQUIRED)
    assert runtime.events == [] and session.diagnostics() == {}


@pytest.mark.parametrize("consent", [None, 0, 1, "true", "false", {}, []])
def test_capture_rejects_non_boolean_consent_without_native_work(runtime, consent):
    with pytest.raises(ValueError, match="invalid_camera_policy_consent"):
        runtime.session(CameraPurpose.CAPTURE, policy_consent=consent)
    assert runtime.events == []


@pytest.mark.parametrize("purpose", [CameraPurpose.BLOCKED_CHECK, CameraPurpose.SYNTHETIC_CHECK])
def test_diagnostic_mode_cannot_reuse_capture_policy_consent(runtime, purpose):
    with pytest.raises(ValueError, match="invalid_camera_policy_consent"):
        runtime.session(purpose, policy_consent=True)
    assert runtime.events == []


def test_capture_performance_recorder_never_overrides_the_privacy_gate(runtime):
    meter = PerformanceRecorder(PerformanceBackend.PREVIEW, TargetingMethod.DIRECT)
    session = runtime.session(CameraPurpose.CAPTURE, performance=meter)
    session.start()
    assert session.state is CameraState.FAILED and not session.is_alive()
    assert session.poll() == ("error", ERRORS["privacy_blocked"])
    assert runtime.events == []
    assert not meter.report(time.monotonic())["started"]


def test_mock_capture_session_forwards_recorder_to_worker(runtime, monkeypatch):
    meter = PerformanceRecorder(PerformanceBackend.PREVIEW, TargetingMethod.DIRECT)
    original = camera_session.CameraWorker
    passed = []

    class Worker(original):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            passed.append(self.performance)

    monkeypatch.setattr(camera_session, "CameraWorker", Worker)
    monkeypatch.setattr("gaze_mouse.tracking.CAMERA_PRIVACY_BLOCK", "")
    session = runtime.session(CameraPurpose.CAPTURE, performance=meter, policy_consent=True)
    session.start()
    assert runtime.running.wait(3)
    session.close()
    assert session.wait(3)
    assert passed == [meter]
    assert not meter.report(time.monotonic())["started"]
    assert "start" not in runtime.events
    assert runtime.events.index("policy_factory") < runtime.events.index("prepare_policy")
    assert runtime.events.index("prepare_policy") < runtime.events.index("activate_policy")
    assert runtime.events.index("worker_stopped") < runtime.events.index("codec_closed")
    assert runtime.events.index("service_monitor_started") < runtime.events.index("prepare_policy")
    assert runtime.events.index("worker_stopped") < runtime.events.index("service_monitor_closed")
    assert runtime.events.index("service_monitor_closed") < runtime.events.index("codec_closed")
    assert runtime.events.index("codec_closed") < runtime.events.index("acl_removed")


@pytest.mark.parametrize("fault", ["policy_factory", "policy_prepare", "activation"])
def test_capture_policy_failure_cleans_before_profile_and_never_falls_back_to_start(
    runtime, monkeypatch, fault
):
    monkeypatch.setattr("gaze_mouse.tracking.CAMERA_PRIVACY_BLOCK", "")
    runtime.faults[fault] = True
    session = runtime.session(CameraPurpose.CAPTURE, policy_consent=True)
    session.start()
    assert session.wait(3) and session.state is CameraState.FAILED
    assert session.poll() == ("error", ERRORS["isolation_failed"])
    assert "start" not in runtime.events and not runtime.running.is_set()
    assert runtime.events.index("worker_stopped") < runtime.events.index("codec_closed")
    assert runtime.events.index("codec_closed") < runtime.events.index("acl_removed")


def test_capture_cancellation_after_policy_preparation_never_activates(runtime, monkeypatch):
    monkeypatch.setattr("gaze_mouse.tracking.CAMERA_PRIVACY_BLOCK", "")
    session = runtime.session(CameraPurpose.CAPTURE, policy_consent=True)
    runtime.faults["after_policy"] = session.close
    session.start()
    assert session.wait(3) and session.state is CameraState.CLOSED
    assert "prepare_policy" in runtime.events
    assert "activate_policy" not in runtime.events and "start" not in runtime.events
    assert runtime.events.index("worker_stopped") < runtime.events.index("codec_closed")
    assert session.diagnostics()["profile_removed"]


def test_capture_retains_policy_owner_even_if_process_handles_are_closed(runtime, monkeypatch):
    monkeypatch.setattr("gaze_mouse.tracking.CAMERA_PRIVACY_BLOCK", "")
    runtime.faults["policy_retained"] = True
    session = runtime.session(CameraPurpose.CAPTURE, policy_consent=True)
    session.start()
    assert runtime.running.wait(3)
    session.close()
    assert session.wait(3) and session.state is CameraState.FAILED
    assert session.poll() == ("error", ERRORS["isolation_cleanup_failed"])
    assert session.diagnostics()["cleanup_owner_retained"]
    assert "acl_removed" not in runtime.events and "profile_removed" not in runtime.events


@pytest.mark.parametrize("fault", ["policy_prepare", "activation"])
def test_session_does_not_retry_uncertain_policy_cleanup_automatically(runtime, monkeypatch, fault):
    monkeypatch.setattr("gaze_mouse.tracking.CAMERA_PRIVACY_BLOCK", "")
    runtime.faults.update(policy_failed=True, policy_retained=True)
    runtime.faults[fault] = True
    session = runtime.session(CameraPurpose.CAPTURE, policy_consent=True)
    session.start()
    assert session.wait(3) and session.state is CameraState.FAILED
    assert "worker_close" not in runtime.events and "retain" in runtime.events
    assert "acl_removed" not in runtime.events and "profile_removed" not in runtime.events
    assert session.diagnostics()["cleanup_owner_retained"]
    assert session.poll() == ("error", ERRORS["isolation_cleanup_failed"])


def test_real_native_factory_gate_cannot_be_bypassed_by_clearing_capture_gate(runtime, monkeypatch):
    from gaze_mouse.windows_camera_policy import native_camera_policy

    monkeypatch.setattr(
        "gaze_mouse.windows_camera_policy.NATIVE_POLICY_ACTIVATION_BLOCK", "explicit-test-block"
    )
    monkeypatch.setattr("gaze_mouse.tracking.CAMERA_PRIVACY_BLOCK", "")
    monkeypatch.setattr(camera_session, "native_camera_policy", native_camera_policy)
    session = runtime.session(CameraPurpose.CAPTURE, policy_consent=True)
    session.start()
    assert session.wait(3) and session.state is CameraState.FAILED
    assert "prepare_policy" not in runtime.events and "activate_policy" not in runtime.events
    assert "start" not in runtime.events and not runtime.running.is_set()


@pytest.mark.parametrize("fault", ["service_start", "service_close"])
def test_service_monitor_failure_cannot_fall_back_or_lose_a_callback_owner(
    runtime, monkeypatch, fault
):
    monkeypatch.setattr("gaze_mouse.tracking.CAMERA_PRIVACY_BLOCK", "")
    runtime.faults[fault] = True
    session = runtime.session(CameraPurpose.CAPTURE, policy_consent=True)
    session.start()
    if fault == "service_close":
        assert runtime.running.wait(3)
        session.close()
    assert session.wait(3) and session.state is CameraState.FAILED
    assert "start" not in runtime.events
    if fault == "service_start":
        assert "prepare_policy" not in runtime.events and "activate_policy" not in runtime.events
        assert session.diagnostics()["bfe_monitor_closed"]
        assert session._retained_service_monitor is None
    else:
        assert not session.diagnostics()["bfe_monitor_closed"]
        assert session._retained_service_monitor is not None
        assert session.diagnostics()["cleanup_owner_retained"]
        assert session.poll() == ("error", ERRORS["isolation_cleanup_failed"])


@pytest.mark.parametrize("purpose", [CameraPurpose.BLOCKED_CHECK, CameraPurpose.SYNTHETIC_CHECK])
def test_diagnostic_sessions_cannot_be_misreported_as_capture_performance(runtime, purpose):
    meter = PerformanceRecorder(PerformanceBackend.PREVIEW, TargetingMethod.DIRECT)
    with pytest.raises(ValueError, match="invalid_session_performance_recorder"):
        runtime.session(purpose, performance=meter)
    assert runtime.events == []


def test_synthetic_session_accepts_only_three_blank_samples_and_stops_before_cleanup(runtime):
    for index in range(3):
        runtime.replies.put(("observation", FrameObservation(time.monotonic() + index * 0.001, 0)))
    session = runtime.session(CameraPurpose.SYNTHETIC_CHECK)
    session.start()
    assert session.wait(3) and session.state is CameraState.CLOSED
    report = session.diagnostics()
    assert report["device_access"] == "webcam" and report["blank_observations_received"] == 3
    assert not report["camera_opened"] and not report["network_privacy_verified"]
    assert runtime.events.index("worker_stopped") < runtime.events.index("acl_removed")


def test_synthetic_session_cannot_accept_face_features_or_downgrade(runtime):
    runtime.replies.put(("observation", FrameObservation(time.monotonic(), 1, (0.1,) * 8)))
    session = runtime.session(CameraPurpose.SYNTHETIC_CHECK)
    session.start()
    assert session.wait(3) and session.state is CameraState.FAILED
    assert session.diagnostics()["blank_observations_received"] == 0
    assert runtime.events.count("start") == 1


def test_blocked_check_requires_gate_before_staging(runtime, monkeypatch):
    monkeypatch.setattr("gaze_mouse.tracking.CAMERA_PRIVACY_BLOCK", "")
    with pytest.raises(RuntimeError, match="requires_camera_privacy_block"):
        runtime.session().start()
    assert runtime.events == []


def test_blocked_session_stops_worker_before_acl_and_profile_and_records_only_metadata(runtime):
    runtime.replies.put(("error", ERRORS["privacy_blocked"]))
    session = runtime.session()
    session.start()
    assert session.wait(3)
    assert session.state is CameraState.CLOSED and session.poll() is None
    assert runtime.events == [
        "prepare",
        "construct",
        "start",
        "worker_close",
        "worker_stopped",
        "workspace_pre_release",
        "acl_removed",
        "profile_removed",
    ]
    report = json.loads((runtime.directory / "session-report.json").read_text(encoding="utf-8"))
    assert report == session.diagnostics()
    assert report["privacy_block_observed"] and report["appcontainer_token_verified"]
    assert report["worker_stopped"] and report["pipes_closed"]
    assert report["network_privacy_verified"] is False
    assert not ({"features", "frames", "camera_image", "face", "observations"} & set(report))
    report["cleanup_observation"]["status"] = "tampered"
    assert session.diagnostics()["cleanup_observation"] == {"status": "no_residue_observed"}


def test_preparation_cancellation_is_nonblocking_and_never_starts_worker(runtime):
    runtime.allow_prepare.clear()
    session = runtime.session()
    session.start()
    assert runtime.preparing.wait(2)
    assert session.state is CameraState.PREPARING and session.is_alive()
    session.close()
    assert session.state is CameraState.STOPPING and not session.wait(0)
    runtime.allow_prepare.set()
    assert session.wait(3)
    assert session.state is CameraState.CLOSED
    assert runtime.events == ["prepare"]


@pytest.mark.parametrize("fault", ["prepare", "close", "cleanup", "guard"])
def test_failure_never_retries_unguarded_and_cleanup_failure_is_visible(runtime, fault):
    runtime.faults[fault] = fault != "guard"
    runtime.replies.put(("error", ERRORS["privacy_blocked"]))
    session = runtime.session()
    session.start()
    assert session.wait(3) and session.state is CameraState.FAILED
    assert session.poll() == (
        "error",
        ERRORS["isolation_cleanup_failed" if fault in {"close", "cleanup"} else "isolation_failed"],
    )
    assert runtime.events.count("prepare") == 1 and runtime.events.count("start") <= 1
    report = session.diagnostics()
    if fault == "close":
        assert report["cleanup_deferred"] is True
        assert report["cleanup_owner_retained"] is True
        assert not report["worker_stopped"] and not report["profile_removed"]
        assert "acl_removed" not in runtime.events and "profile_removed" not in runtime.events
    assert "private-native-error" not in (runtime.directory / "session-report.json").read_text(
        encoding="utf-8"
    )


def test_unexpected_observation_cannot_pass_blocked_diagnostic(runtime):
    runtime.replies.put(("observation", FrameObservation(time.monotonic(), 0)))
    session = runtime.session()
    session.start()
    assert session.wait(3)
    assert session.state is CameraState.FAILED
    assert session.poll() == ("error", ERRORS["isolation_failed"])
    assert not session.diagnostics()["privacy_block_observed"]


def test_idle_close_prevents_start_and_bad_wait_is_rejected(runtime):
    session = runtime.session()
    session.close()
    assert session.state is CameraState.CLOSED and session.wait(0)
    with pytest.raises(RuntimeError, match="cannot_be_restarted"):
        session.start()
    for timeout in (-1, 61, float("nan"), float("inf"), True):
        with pytest.raises(ValueError, match="invalid_session_wait_timeout"):
            session.wait(timeout)
    assert not runtime.events


@pytest.mark.parametrize("age", [0.1, 0.4, -0.1])
def test_session_mailbox_rechecks_freshness_and_close_discards_it(runtime, monkeypatch, age):
    monkeypatch.setattr("gaze_mouse.tracking.CAMERA_PRIVACY_BLOCK", "")
    session = runtime.session(CameraPurpose.CAPTURE)
    # Exercise the UI-facing mailbox contract, separately from the worker's own recheck.
    session._state = CameraState.RUNNING
    session._observation = FrameObservation(time.monotonic() - age, 1, (0.1,) * 8)
    result = session.poll()
    assert result[0] == "observation" and result[1].confidence == (1 if age == 0.1 else 0)
    assert session.poll() is None
    session._observation = FrameObservation(time.monotonic(), 1, (0.1,) * 8)
    session.close()
    assert session.poll() is None
    session._done.set()


def test_thread_creation_failure_has_no_partial_owner(runtime, monkeypatch):
    monkeypatch.setattr(
        camera_session.threading,
        "Thread",
        lambda **kwargs: SimpleNamespace(
            start=lambda: (_ for _ in ()).throw(RuntimeError("failed"))
        ),
    )
    session = runtime.session()
    session.start()
    assert session.state is CameraState.FAILED and session.wait(0)
    assert runtime.events == []
