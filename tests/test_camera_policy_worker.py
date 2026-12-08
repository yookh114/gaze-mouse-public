"""Connect the worker owner to WFP doubles; no process, DLL, device or network calls."""

import ctypes
import io
import json
import time
from contextlib import contextmanager
from dataclasses import replace
from threading import Event
from threading import Thread as PythonThread
from types import SimpleNamespace

import pytest
from test_windows_camera_policy import JournalModel, NativeApiModel

from gaze_mouse import camera_session as session_module
from gaze_mouse import camera_worker, protection_host
from gaze_mouse.camera_network_policy_design import PolicyLifetime
from gaze_mouse.camera_protection import ProtectionOwner
from gaze_mouse.camera_protocol import ERRORS
from gaze_mouse.camera_session import CameraPurpose, CameraSession, CameraState
from gaze_mouse.camera_worker import CameraWorker, PreparedCameraIsolation
from gaze_mouse.core import FrameObservation
from gaze_mouse.protection_protocol import ProtectionCommand, ProtectionRequest
from gaze_mouse.windows_bfe_monitor import BfeMonitorError
from gaze_mouse.windows_camera_policy import CameraPolicyError, OwnershipPlan, WindowsCameraPolicy
from gaze_mouse.windows_isolation import AppContainerPolicy, DeviceAccess
from gaze_mouse.windows_process import CameraLaunchCleanupError, CameraLaunchMode

PROFILE = AppContainerPolicy("S-1-15-2-11-22-33-44-55-66-77")


@pytest.fixture
def prepared_worker(tmp_path, monkeypatch, request):
    def forbidden(*args, **kwargs):
        pytest.fail("No native DLL, thread, subprocess or camera in this integration model")

    monkeypatch.setattr(ctypes, "WinDLL", forbidden)
    monkeypatch.setattr(camera_worker.threading, "Thread", forbidden)
    monkeypatch.setattr(camera_worker.subprocess, "Popen", forbidden)
    monkeypatch.setattr(camera_worker, "camera_environment", lambda: {"SystemRoot": "C:\\Windows"})
    events, faults, processes = [], {}, []
    api, log = NativeApiModel(events), JournalModel(events)
    profile = AppContainerPolicy(PROFILE.sid, getattr(request, "param", DeviceAccess.NONE))
    plan = OwnershipPlan(profile, PolicyLifetime.NONPERSISTENT)
    engine = WindowsCameraPolicy(plan, log, api=api)
    runtime, temporary = tmp_path / "runtime", tmp_path / "temp"
    runtime.mkdir()
    temporary.mkdir()
    (runtime / "GazeMouse-CameraWorker.exe").write_bytes(b"model-only, never executed")
    model = runtime / "_internal/models/face_landmarker.task"
    model.parent.mkdir(parents=True)
    model.write_bytes(b"model-only, never inferred")
    isolation = PreparedCameraIsolation(runtime, temporary, profile)

    class OwnedProcessModel:
        def __init__(self, command, environment, *, isolation, launch_mode):
            assert isolation == profile and launch_mode is CameraLaunchMode.SUSPENDED
            assert environment["TEMP"] == environment["TMP"] == str(temporary)
            assert "JEV_API_KEY" not in environment
            self.command = command
            self.profile = profile
            self.suspended = self.isolation_verified = True
            self.stopped = self.closed = False
            self.stdin, self.stdout = io.BytesIO(), io.BytesIO()
            events.append("launch_suspended")
            processes.append(self)
            if faults.get("launch_cleanup"):
                raise CameraLaunchCleanupError(self)

        def poll(self):
            return 0 if self.stopped or faults.get("primary_exit") else None

        def verify_suspended(self, profile):
            events.append("verify_held_worker")
            if self.profile != profile or not self.suspended or self.poll() is not None:
                raise RuntimeError("held_worker_identity_changed")

        def resume_after_policy(self, profile):
            assert self.profile == profile and self.suspended and not self.stopped
            events.append("resume_policy_worker")
            self.suspended = False
            if faults.get("resume"):
                raise OSError("resume_failed")

        def verify_running(self, profile):
            events.append("verify_running_worker")
            if (
                self.profile != profile
                or self.suspended
                or self.poll() is not None
                or faults.get("running_token")
            ):
                raise RuntimeError("running_worker_identity_changed")

        def stop_and_wait(self):
            if self.stopped:
                return
            events.append("stop_owned_job")
            if faults.get("stop"):
                raise RuntimeError("whole_job_not_stopped")
            self.stopped = True
            events.append("whole_job_quiescent")

        def close(self):
            if self.closed:
                return
            assert self.stopped and not api.filters and not api.sublayers
            events.append("close_owned_handles")
            if faults.get("handle_close"):
                raise OSError("handle_close_failed")
            self.stdin.close()
            self.stdout.close()
            self.closed = True

    monkeypatch.setattr(camera_worker, "WindowsCameraProcess", OwnedProcessModel)
    worker = CameraWorker(0, model, isolation=isolation)
    return SimpleNamespace(
        worker=worker,
        engine=engine,
        api=api,
        log=log,
        events=events,
        faults=faults,
        processes=processes,
        profile=isolation,
    )


def enable_model_activation(state, monkeypatch):
    """Gate overrides are confined to this no-native model, never product source."""
    monkeypatch.setattr("gaze_mouse.tracking.CAMERA_PRIVACY_BLOCK", "")
    monkeypatch.setattr("gaze_mouse.windows_camera_policy.NATIVE_POLICY_ACTIVATION_BLOCK", "")

    class ServiceMonitorModel:
        def check(self):
            state.events.append("check_bfe_service")
            if state.faults.get("service_changed"):
                raise BfeMonitorError("bfe_monitor_session_invalidated")

    monkeypatch.setattr(camera_worker, "WindowsBfeMonitor", ServiceMonitorModel)
    state.service_monitor = ServiceMonitorModel()
    prepare = state.worker.prepare_policy

    def prepare_with_monitor(engine, **kwargs):
        kwargs.setdefault("service_monitor", state.service_monitor)
        return prepare(engine, **kwargs)

    monkeypatch.setattr(state.worker, "prepare_policy", prepare_with_monitor)

    class ReaderModel:
        def __init__(self, **kwargs):
            self.alive = False

        def start(self):
            state.events.append("start_ipc_reader")
            if state.faults.get("reader_start"):
                raise RuntimeError("reader_start_failed")
            self.alive = True

        def join(self, *, timeout):
            state.events.append("join_ipc_reader")
            if not state.faults.get("reader_stuck"):
                self.alive = False

        def is_alive(self):
            return self.alive

    monkeypatch.setattr(camera_worker.threading, "Thread", ReaderModel)


@pytest.mark.parametrize("prepared_worker", [DeviceAccess.WEBCAM], indirect=True)
class TestPolicyActivation:
    @pytest.mark.parametrize("blocked_gate", ["capture", "native"])
    def test_either_gate_blocks_resume_and_reader(self, prepared_worker, monkeypatch, blocked_gate):
        state = prepared_worker
        state.worker.prepare_policy(state.engine)
        monkeypatch.setattr(
            "gaze_mouse.tracking.CAMERA_PRIVACY_BLOCK",
            "explicit-test-block" if blocked_gate == "capture" else "",
        )
        monkeypatch.setattr(
            "gaze_mouse.windows_camera_policy.NATIVE_POLICY_ACTIVATION_BLOCK",
            "explicit-test-block" if blocked_gate == "native" else "",
        )
        if blocked_gate == "capture":
            monkeypatch.setattr(
                "gaze_mouse.windows_camera_policy.NATIVE_POLICY_ACTIVATION_BLOCK", ""
            )
        else:
            monkeypatch.setattr("gaze_mouse.tracking.CAMERA_PRIVACY_BLOCK", "")
        with pytest.raises(RuntimeError, match="capture_blocked"):
            state.worker.activate_policy()
        assert state.worker.process.suspended and state.worker.reader is None
        assert "resume_policy_worker" not in state.events
        state.worker.close()

    def test_active_owner_streams_only_after_health_checks_and_reader_start(
        self, prepared_worker, monkeypatch
    ):
        state = prepared_worker
        enable_model_activation(state, monkeypatch)
        state.worker.prepare_policy(state.engine)
        state.worker.activate_policy()
        sample = FrameObservation(time.monotonic(), 1, (0.1,) * 8)
        state.worker.mailbox.put(("observation", sample))
        assert state.worker.poll() == ("observation", sample)
        assert state.events.index("commit") < state.events.index("resume_policy_worker")
        assert state.events.index("resume_policy_worker") < state.events.index(
            "verify_running_worker"
        )
        assert state.events.index("verify_running_worker") < state.events.index("start_ipc_reader")
        assert state.worker.policy_report()["state"] == "active"
        assert not state.worker.policy_report()["network_privacy_verified"]
        with pytest.raises(RuntimeError, match="activation_not_ready"):
            state.worker.activate_policy()
        assert state.events.count("resume_policy_worker") == 1
        state.worker.close()
        assert state.events.index("whole_job_quiescent") < state.events.index("delete_filter")
        assert state.events.index("close_owned_handles") < state.events.index("join_ipc_reader")
        assert not state.worker.policy_report()["cleanup_owner_retained"]
        assert state.worker.poll() is None

    @pytest.mark.parametrize("fault", ["resume", "running_token", "reader_start"])
    def test_failed_activation_never_starts_a_second_worker_and_cleans_policy(
        self, prepared_worker, monkeypatch, fault
    ):
        state = prepared_worker
        enable_model_activation(state, monkeypatch)
        state.worker.prepare_policy(state.engine)
        state.faults[fault] = True
        with pytest.raises((RuntimeError, OSError)):
            state.worker.activate_policy()
        assert state.events.count("launch_suspended") == 1
        assert state.worker.process.closed and not state.api.filters and not state.api.sublayers
        assert state.worker.closing.is_set()
        assert state.worker.poll()[0] == "error"

    def test_failed_activation_retains_uncertain_stop_without_automatic_retry(
        self, prepared_worker, monkeypatch
    ):
        state = prepared_worker
        enable_model_activation(state, monkeypatch)
        state.worker.prepare_policy(state.engine)
        state.faults.update(running_token=True, stop=True)
        with pytest.raises(ExceptionGroup, match="activation_and_cleanup_failed"):
            state.worker.activate_policy()
        assert state.events.count("stop_owned_job") == 1
        assert not state.worker.process.closed and len(state.api.filters) == 4
        assert (
            state.worker.reader is None and state.worker.policy_report()["cleanup_owner_retained"]
        )
        state.faults.clear()
        state.worker.close()
        assert state.worker.process.closed and not state.api.filters

    def test_running_health_loss_discards_a_queued_valid_observation(
        self, prepared_worker, monkeypatch
    ):
        state = prepared_worker
        enable_model_activation(state, monkeypatch)
        state.worker.prepare_policy(state.engine)
        state.worker.activate_policy()
        state.worker.mailbox.put(("observation", FrameObservation(time.monotonic(), 1, (0.1,) * 8)))
        state.faults["running_token"] = True
        assert state.worker.poll() == ("error", ERRORS["isolation_failed"])
        assert state.worker.process.closed and not state.api.filters
        assert state.events.count("resume_policy_worker") == 1

    def test_unconfirmed_reader_shutdown_remains_owned_until_explicit_close_retry(
        self, prepared_worker, monkeypatch
    ):
        state = prepared_worker
        enable_model_activation(state, monkeypatch)
        state.worker.prepare_policy(state.engine)
        state.worker.activate_policy()
        state.faults["reader_stuck"] = True
        with pytest.raises(RuntimeError, match="reader_stop_unconfirmed"):
            state.worker.close()
        assert state.worker.policy_report()["cleanup_owner_retained"]
        state.faults.clear()
        state.worker.close()
        assert not state.worker.policy_report()["cleanup_owner_retained"]

    def test_close_request_drops_a_queued_sample_before_native_teardown(
        self, prepared_worker, monkeypatch
    ):
        state = prepared_worker
        enable_model_activation(state, monkeypatch)
        state.worker.prepare_policy(state.engine)
        state.worker.activate_policy()
        state.worker.mailbox.put(("observation", FrameObservation(time.monotonic(), 1, (0.1,) * 8)))
        state.worker.closing.set()
        assert state.worker.poll() is None
        assert not state.worker.process.stopped
        state.worker.close()
        assert state.worker.process.closed and not state.api.filters

    def test_synthetic_diagnostic_cannot_be_promoted_to_capture(self, prepared_worker, monkeypatch):
        state = prepared_worker
        enable_model_activation(state, monkeypatch)
        state.worker = CameraWorker(
            0,
            state.profile.runtime / "_internal/models/face_landmarker.task",
            isolation=state.profile,
            synthetic=True,
        )
        state.worker.prepare_policy(state.engine, service_monitor=state.service_monitor)
        with pytest.raises(RuntimeError, match="activation_not_ready"):
            state.worker.activate_policy()
        assert state.worker.reader is None and state.worker.process.suspended
        state.worker.close()

    def test_capture_cannot_activate_without_an_armed_service_monitor(
        self, prepared_worker, monkeypatch
    ):
        state = prepared_worker
        enable_model_activation(state, monkeypatch)
        state.worker.prepare_policy(state.engine)
        state.worker._service_monitor = None
        with pytest.raises(RuntimeError, match="activation_not_ready"):
            state.worker.activate_policy()
        assert state.worker.process.suspended and state.worker.reader is None
        state.worker.close()

    @pytest.mark.parametrize("phase", ["before_resume", "running"])
    def test_observed_service_change_stops_owner_without_publishing_a_sample(
        self, prepared_worker, monkeypatch, phase
    ):
        state = prepared_worker
        enable_model_activation(state, monkeypatch)
        state.worker.prepare_policy(state.engine)
        if phase == "running":
            state.worker.activate_policy()
        state.faults["service_changed"] = True
        state.worker.mailbox.put(("observation", FrameObservation(time.monotonic(), 1, (0.1,) * 8)))
        if phase == "before_resume":
            with pytest.raises(BfeMonitorError):
                state.worker.activate_policy()
            assert "resume_policy_worker" not in state.events
        else:
            assert state.worker.poll() == ("error", ERRORS["isolation_failed"])
        assert state.worker.process.closed and not state.api.filters and not state.api.sublayers
        assert state.worker.poll()[0] == "error"


def test_invalid_service_monitor_is_rejected_before_worker_launch(prepared_worker):
    state = prepared_worker
    with pytest.raises(ValueError, match="invalid_camera_service_monitor"):
        state.worker.prepare_policy(state.engine, service_monitor=object())
    assert state.worker.process is None and not state.api.filters and "open" not in state.events


def test_capability_free_preparation_cannot_be_promoted_to_capture(prepared_worker, monkeypatch):
    state = prepared_worker
    enable_model_activation(state, monkeypatch)
    state.worker.prepare_policy(state.engine)
    with pytest.raises(RuntimeError, match="activation_not_ready"):
        state.worker.activate_policy()
    assert state.worker.reader is None and state.worker.process.suspended
    state.worker.close()


def test_preparation_failure_retains_uncertain_stop_without_automatic_retry(prepared_worker):
    state = prepared_worker
    state.api.failure = "add_filter"
    state.faults["stop"] = True
    with pytest.raises(ExceptionGroup, match="preparation_and_cleanup_failed"):
        state.worker.prepare_policy(state.engine)
    assert state.events.count("stop_owned_job") == 1
    assert (
        not state.worker.process.closed and state.worker.policy_report()["cleanup_owner_retained"]
    )
    state.api.failure = None
    state.faults.clear()
    state.worker.close()
    assert state.worker.process.closed and not state.api.filters and not state.api.sublayers


@pytest.mark.parametrize("prepared_worker", [DeviceAccess.WEBCAM], indirect=True)
@pytest.mark.parametrize("retry_route", ["session", "disconnected_host"])
def test_session_retry_keeps_real_policy_journal_usable_until_owned_filter_cleanup(
    prepared_worker, tmp_path, monkeypatch, retry_route
):
    state = prepared_worker
    directory = tmp_path / "session-owner"
    directory.mkdir()
    codecs = []

    class Codec:
        def __init__(self):
            self.closed = False
            codecs.append(self)

        def protect(self, data, context):
            assert not self.closed
            state.events.append("protect_" + json.loads(data)["phase"])
            return data  # Test-only identity codec; real DPAPI is prohibited by the fixture.

        def close(self):
            self.closed = True
            state.events.append("codec_closed")

    class Monitor:
        closed = False

        def start(self):
            pass

        def check(self):
            assert not self.closed

        def close(self):
            assert not state.api.filters and not state.api.sublayers
            self.closed = True
            state.events.append("monitor_closed")

    class Workspace:
        def __init__(self, *args, device):
            assert device is DeviceAccess.WEBCAM
            self.directory = directory
            self.stage = "blocked_worker"
            self.retained = False
            self.report = {"profile_created": True, "profile_removed": False}

        @contextmanager
        def prepared(self, **kwargs):
            try:
                yield state.profile
            finally:
                assert not self.retained and state.worker.process.closed
                state.events.append("workspace_closed")
                self.report.update(
                    profile_removed=True,
                    test_acl_removed=True,
                    cleanup_observation={"status": "no_residue_observed"},
                )

        def retain_for_review(self):
            self.retained = True

        def allow_removal_after_cleanup(self):
            assert self.retained and not state.api.filters and not state.api.sublayers
            self.retained = False

        def cleanup_before_release(self):
            assert state.worker.process.closed and codecs[0].closed
            assert not state.api.filters and not state.api.sublayers

    def policy_factory(plan, journal):
        state.engine = WindowsCameraPolicy(plan, journal, api=state.api)
        return state.engine

    session = CameraSession(
        0, tmp_path, tmp_path, purpose=CameraPurpose.CAPTURE, policy_consent=True
    )
    prepare = state.worker.prepare_policy

    def prepare_then_cancel(*args, **kwargs):
        prepare(*args, **kwargs)
        session.close()  # Never call activate/resume or start the IPC reader.

    monkeypatch.setattr(state.worker, "prepare_policy", prepare_then_cancel)
    monkeypatch.setattr(session_module, "CameraWorker", lambda *a, **kw: state.worker)
    monkeypatch.setattr(session_module, "IsolationWorkspace", Workspace)
    monkeypatch.setattr(session_module, "WindowsJournalCodec", Codec)
    monkeypatch.setattr(session_module, "WindowsBfeMonitor", Monitor)
    monkeypatch.setattr(camera_worker, "WindowsBfeMonitor", Monitor)
    monkeypatch.setattr(session_module, "WindowsCameraProcess", camera_worker.WindowsCameraProcess)
    monkeypatch.setattr(session_module, "native_camera_policy", policy_factory)
    state.faults["stop"] = True
    session._state = CameraState.PREPARING
    owner = None
    if retry_route == "disconnected_host":
        # Keep the product owner/session/worker/policy/journal path; only replace
        # the thread launcher and interactive choice, never perform real capture.
        monkeypatch.setattr(session, "start", session._run)
        owner = ProtectionOwner(
            SimpleNamespace(directory=tmp_path, state_directory=tmp_path),
            "a" * 32,
            session_factory=lambda *a, **kw: session,
        )
        owner.dispatch(ProtectionRequest("a" * 32, 0, ProtectionCommand.START, 0).encode())
    else:
        session._run()  # The fixture prohibits native calls and launcher threads.
    try:
        assert session.wait(0) and session.state is CameraState.FAILED
        assert len(state.api.filters) == 4 and len(state.api.sublayers) == 1
        assert not codecs[0].closed and "workspace_closed" not in state.events
        assert state.worker.process.suspended and state.worker.reader is None
        state.faults.clear()
        if owner is None:
            session.retry_cleanup()
        else:
            owner.dispatch(ProtectionRequest("a" * 32, 1, ProtectionCommand.STOP).encode())

            def confirm():
                assert len(state.api.filters) == 4 and not codecs[0].closed
                assert not owner.cleanup_complete and session._workspace_lease is not None
                return True

            monkeypatch.setattr(protection_host, "_confirm_cleanup_retry", confirm)
            protection_host._retry_retained_cleanup(owner)
            assert owner.cleanup_complete
        assert not state.api.filters and not state.api.sublayers
        assert state.worker.process.closed and codecs[0].closed
        assert not session.diagnostics()["cleanup_owner_retained"]
        assert state.events.index("whole_job_quiescent") < state.events.index("delete_filter")
        assert state.events.index("protect_complete") < state.events.index("codec_closed")
        assert state.events.index("monitor_closed") < state.events.index("codec_closed")
        assert state.events.index("codec_closed") < state.events.index("workspace_closed")
        assert "resume_policy_worker" not in state.events
        assert not session.diagnostics()["network_privacy_verified"]
    finally:
        if session._workspace_lease is not None:
            state.faults.clear()
            if owner is not None and owner._cleanup_started:
                owner.retry_cleanup()
            else:
                session.retry_cleanup()


def test_policy_preparation_connects_exact_static_owner_without_reader_or_capture(prepared_worker):
    state = prepared_worker
    state.worker.prepare_policy(state.engine)
    process = state.worker.process
    assert process.suspended and not process.stopped and state.worker.reader is None
    assert state.worker.started_at is None and len(state.api.filters) == 4
    assert state.events.index("launch_suspended") < state.events.index("open")
    assert state.events.index("read_filter") < state.events.index("commit")
    assert state.worker.poll() is None
    assert state.worker.policy_report() == {
        "check_kind": "camera-network-policy-design",
        "state": "prepared_inert",
        "policy_lifetime": "nonpersistent_explicit_cleanup",
        "planned_filter_count": 4,
        "filter_readback_verified": True,
        "session_retained": True,
        "worker_stopped": False,
        "camera_capture_authorized": False,
        "network_privacy_verified": False,
        "cleanup_owner_retained": True,
    }
    with pytest.raises(RuntimeError, match="cannot_start_capture"):
        state.worker.start()
    state.worker.close()
    assert state.events.index("whole_job_quiescent") < state.events.index("delete_filter")
    assert state.events.index("close") < state.events.index("close_owned_handles")
    assert process.closed and process.stdin.closed and process.stdout.closed
    assert not state.worker.policy_report()["cleanup_owner_retained"]


def test_inert_preparation_never_publishes_queued_samples_or_runs_startup_timeout(prepared_worker):
    state = prepared_worker
    state.worker.prepare_policy(state.engine)
    state.worker.mailbox.put(("observation", FrameObservation(time.monotonic(), 1, (0.1,) * 8)))
    state.worker.started_at = time.monotonic() - 60
    assert state.worker.poll() is None and state.worker.failure is None
    assert state.worker.process.suspended and not state.worker.process.stopped
    state.worker.close()
    assert state.worker.poll() is None


@pytest.mark.parametrize(
    "fault", ["missing_filter", "primary_exit", "token_changed", "bfe_unavailable"]
)
def test_health_failure_stops_worker_and_latches_error_without_relaunch(prepared_worker, fault):
    state = prepared_worker
    state.worker.prepare_policy(state.engine)
    if fault == "missing_filter":
        state.api.filters.pop(state.engine.plan.filters[0])
    elif fault == "primary_exit":
        state.faults["primary_exit"] = True
    elif fault == "token_changed":
        state.worker.process.profile = AppContainerPolicy("S-1-15-2-21-22-33-44-55-66-77")
    else:
        state.api.failure = "read_filter"
    reply = state.worker.poll()
    if fault == "bfe_unavailable":
        assert reply == ("error", ERRORS["isolation_cleanup_failed"])
        assert state.worker.policy_report()["cleanup_owner_retained"]
        assert state.worker.process.stopped and not state.worker.process.closed
        state.api.failure = None
        state.worker.close()
    else:
        assert reply == ("error", ERRORS["isolation_failed"])
        assert state.worker.process.closed
    assert state.events.count("launch_suspended") == 1 and len(state.processes) == 1
    assert state.worker.closing.is_set() and state.worker.poll() == reply
    with pytest.raises(RuntimeError):
        state.worker.prepare_policy(state.engine)


@pytest.mark.parametrize(
    "fault", ["stop", "delete_filter", "delete_sublayer", "close", "journal", "handle_close"]
)
def test_failed_cleanup_retains_owners_and_pipes_until_explicit_retry(prepared_worker, fault):
    state = prepared_worker
    state.worker.prepare_policy(state.engine)
    if fault in {"stop", "handle_close"}:
        state.faults[fault] = True
    elif fault == "journal":
        state.log.failure = "complete"
    else:
        state.api.failure = fault
    with pytest.raises((OSError, RuntimeError, ExceptionGroup)):
        state.worker.close()
    process = state.worker.process
    assert not process.closed and not process.stdin.closed and not process.stdout.closed
    assert state.worker.policy_report()["cleanup_owner_retained"]
    assert state.worker.poll() == ("error", ERRORS["isolation_cleanup_failed"])
    if fault == "stop":
        assert len(state.api.filters) == 4 and "delete_filter" not in state.events
    state.faults.clear()
    state.log.failure = state.api.failure = None
    state.worker.close()
    assert process.closed and not state.api.filters and not state.api.sublayers
    assert not state.worker.policy_report()["cleanup_owner_retained"]
    before = list(state.events)
    state.worker.close()
    assert state.events == before


def test_health_and_stop_failure_does_not_release_or_automatically_retry_owner(prepared_worker):
    state = prepared_worker
    state.worker.prepare_policy(state.engine)
    state.api.filters.pop(state.engine.plan.filters[0])
    state.faults["stop"] = True
    assert state.worker.poll() == ("error", ERRORS["isolation_cleanup_failed"])
    assert state.events.count("stop_owned_job") == 1
    assert not state.worker.process.closed and len(state.api.filters) == 3
    before = list(state.events)
    assert state.worker.poll() == ("error", ERRORS["isolation_cleanup_failed"])
    assert state.events == before
    state.faults.clear()
    state.worker.close()


def test_failed_launch_cleanup_retains_transferred_process_but_creates_no_filters(prepared_worker):
    state = prepared_worker
    state.faults.update(launch_cleanup=True, stop=True)
    with pytest.raises(RuntimeError, match="whole_job_not_stopped"):
        state.worker.prepare_policy(state.engine)
    assert state.worker.process is state.processes[0]
    assert not state.api.filters and not state.api.sublayers and "open" not in state.events
    assert state.worker.policy_report()["cleanup_owner_retained"]
    state.faults.clear()
    state.worker.close()
    assert state.worker.process.closed


@pytest.mark.parametrize(
    "scope",
    ["dynamic", "foreign_profile", "used", "closed", "unisolated", "invalid_engine", "nonwindows"],
)
def test_invalid_policy_preparation_scope_never_launches_or_opens_engine(
    prepared_worker, monkeypatch, scope
):
    state = prepared_worker
    engine = state.engine
    if scope == "dynamic":
        engine = WindowsCameraPolicy(
            replace(engine.plan, lifetime=PolicyLifetime.DYNAMIC), state.log, api=state.api
        )
    elif scope == "foreign_profile":
        engine = WindowsCameraPolicy(
            replace(engine.plan, profile=AppContainerPolicy("S-1-15-2-21-22-33-44-55-66-77")),
            state.log,
            api=state.api,
        )
    elif scope == "used":
        engine._opened_once = True
    elif scope == "closed":
        engine.close()
    elif scope == "unisolated":
        state.worker.isolation = None
    elif scope == "invalid_engine":
        engine = SimpleNamespace(plan=state.engine.plan)
    else:
        monkeypatch.setattr(camera_worker.sys, "platform", "linux")
    with pytest.raises((ValueError, CameraPolicyError)):
        state.worker.prepare_policy(engine)
    assert not state.processes and not state.api.filters and not state.events


def test_prepared_owner_and_closed_worker_cannot_be_reused(prepared_worker):
    state = prepared_worker
    state.worker.prepare_policy(state.engine)
    with pytest.raises(RuntimeError, match="cannot be restarted"):
        state.worker.prepare_policy(state.engine)
    state.worker.close()
    with pytest.raises(RuntimeError):
        state.worker.prepare_policy(state.engine)
    assert len(state.processes) == 1


@pytest.mark.parametrize("fault", ["add_filter", "commit", "read_sublayer"])
def test_preparation_failure_stops_owned_job_before_transaction_cleanup(prepared_worker, fault):
    state = prepared_worker
    state.api.failure = fault
    with pytest.raises((CameraPolicyError, ExceptionGroup)):
        state.worker.prepare_policy(state.engine)
    assert state.worker.process.stopped and state.worker.reader is None
    assert state.events.index("whole_job_quiescent") < state.events.index("abort")
    state.api.failure = None
    state.worker.close()
    assert state.worker.process.closed and not state.api.filters and not state.api.sublayers


@pytest.mark.parametrize("mismatch", ["flags", "sid", "identifier", "missing"])
def test_pending_native_mismatch_stops_worker_and_aborts_without_commit(
    prepared_worker, monkeypatch, mismatch
):
    state = prepared_worker
    original = state.api._return_filter
    altered_sid = ctypes.create_string_buffer(state.engine._sid_bytes[:-1] + b"\xff")

    def altered(native, returned):
        if native is not None:
            if mismatch == "flags":
                native.flags = 0x60
            elif mismatch == "sid":
                native.conditions[0].value.pointer = ctypes.addressof(altered_sid)
            elif mismatch == "identifier":
                native.identifier ^= 1
            else:
                return original(None, returned)
        return original(native, returned)

    monkeypatch.setattr(state.api, "_return_filter", altered)
    with pytest.raises(RuntimeError):
        state.worker.prepare_policy(state.engine)
    assert "commit" not in state.events and "delete_filter" not in state.events
    assert state.events.index("whole_job_quiescent") < state.events.index("abort")
    assert not state.api.filters and not state.api.sublayers and state.engine._closed
    assert state.worker.process.closed and state.worker.reader is None
    assert not state.worker.policy_report()["cleanup_owner_retained"]


def test_cancel_during_pending_readback_aborts_before_commit(prepared_worker, monkeypatch):
    state = prepared_worker
    original = state.api._return_filter

    def cancel(native, returned):
        if native is not None:
            state.worker.closing.set()
        return original(native, returned)

    monkeypatch.setattr(state.api, "_return_filter", cancel)
    with pytest.raises(RuntimeError, match="camera_policy_worker_identity_unconfirmed"):
        state.worker.prepare_policy(state.engine)
    assert "commit" not in state.events and "delete_filter" not in state.events
    assert state.events.index("whole_job_quiescent") < state.events.index("abort")
    assert state.worker.process.closed and not state.api.filters and not state.api.sublayers
    assert (
        state.worker.reader is None and not state.worker.policy_report()["cleanup_owner_retained"]
    )


def test_cancellation_during_commit_never_resumes_or_releases_an_active_owner(
    prepared_worker, monkeypatch
):
    state = prepared_worker
    in_commit, release_commit = Event(), Event()
    errors = []
    original = state.api.FwpmTransactionCommit0

    def commit(*args):
        if not in_commit.is_set():
            in_commit.set()
            if not release_commit.wait(3):
                raise RuntimeError("model_commit_wait_expired")
        return original(*args)

    def prepare():
        try:
            state.worker.prepare_policy(state.engine)
        except Exception as error:
            errors.append(error)

    def close():
        try:
            state.worker.close()
        except Exception as error:
            errors.append(error)

    monkeypatch.setattr(state.api, "FwpmTransactionCommit0", commit)
    # Python threads only; the fixture still prohibits launcher/IPC threads and
    # any real Windows process, Job, WFP or camera calls.
    preparation_thread = PythonThread(target=prepare)
    close_thread = PythonThread(target=close)
    preparation_thread.start()
    try:
        assert in_commit.wait(3)
        close_thread.start()
        assert state.worker.closing.wait(3)
    finally:
        release_commit.set()
        preparation_thread.join(3)
        if close_thread.ident is not None:
            close_thread.join(3)
    assert not preparation_thread.is_alive() and not close_thread.is_alive()
    assert len(errors) == 1 and str(errors[0]) == "camera_policy_worker_identity_unconfirmed"
    assert state.events.count("launch_suspended") == 1
    assert state.events.index("whole_job_quiescent") < state.events.index("delete_filter")
    assert state.worker.process.closed and not state.api.filters and not state.api.sublayers
    assert state.worker.reader is None and state.worker.poll() == (
        "error",
        ERRORS["isolation_failed"],
    )
