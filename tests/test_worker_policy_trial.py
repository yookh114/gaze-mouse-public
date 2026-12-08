"""Trial orchestration uses product owners and doubles, never real system calls."""

import importlib.util
import io
import json
import sys
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree as ET

import pytest
from test_camera_policy_journal import ProtectedCodecModel
from test_camera_policy_worker import prepared_worker as prepared_worker
from test_network_evidence import drop_document
from test_policy_trial import ProfileModel

from gaze_mouse import isolation_workspace, windows_profile
from gaze_mouse.camera_network_policy_design import AuthorizationLayer
from gaze_mouse.camera_worker import CameraWorker
from gaze_mouse.windows_camera_policy import LAYERS
from gaze_mouse.windows_isolation import DeviceAccess, SidAndAttributes
from gaze_mouse.windows_process import CameraLaunchCleanupError


@pytest.fixture
def worker_trial(prepared_worker, monkeypatch, tmp_path):
    state = prepared_worker
    scripts = Path(__file__).resolve().parents[1] / "scripts"
    monkeypatch.syspath_prepend(str(scripts))
    spec = importlib.util.spec_from_file_location(
        "worker_policy_trial", scripts / "check_worker_policy_trial.py"
    )
    trial = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(trial)
    package = tmp_path / "package"
    source = package / "GazeMouse-CameraWorker"
    source.mkdir(parents=True)
    (source / "GazeMouse-CameraWorker.exe").write_bytes(b"fixture only, never run")
    model = package / "_internal/models/face_landmarker.task"
    model.parent.mkdir(parents=True)
    model.write_bytes(b"fixture only, never inferred")
    directory = tmp_path / "trial"
    directory.mkdir()
    workers, grants = [], []

    class TrialProfile(ProfileModel):
        def create(self, name, display, description, capabilities, count, sid):
            assert name.startswith("GazeMouse.Probe.") and display == name
            if state.engine.plan.profile.device is DeviceAccess.WEBCAM:
                assert capabilities is not None and count == 2
            else:
                assert capabilities is None and count == 0
            self.events.append("profile_create")
            if self.failure == "create":
                return -2147024713
            sid._obj.value = 123
            return 0

    profile = TrialProfile(state.events)
    if state.engine.plan.profile.device is DeviceAccess.WEBCAM:
        profile.kernel = SimpleNamespace()

        @contextmanager
        def devices(device, kernel):
            assert device is DeviceAccess.WEBCAM and kernel is profile.kernel
            yield (SidAndAttributes * 2)()

        monkeypatch.setattr(windows_profile, "device_capabilities", devices)
    codec = ProtectedCodecModel()
    codec.close = lambda: state.events.append("crypto_close")
    monkeypatch.setattr(trial, "is_administrator", lambda: True)
    monkeypatch.setattr(trial, "WindowsJournalCodec", lambda: codec)
    monkeypatch.setattr(trial, "bind_native_api", lambda: state.api)
    monkeypatch.setattr(isolation_workspace, "WindowsProfile", lambda: profile)
    monkeypatch.setattr(isolation_workspace, "inspect_package", lambda path: None)
    monkeypatch.setattr(
        isolation_workspace, "profile_environment", lambda *args: (state.profile.temporary, {})
    )
    monkeypatch.setattr(
        isolation_workspace.subprocess, "run", lambda *a, **kw: pytest.fail("No real subprocess")
    )

    def acl(workspace, operation, identity):
        assert workspace.directory.parent == directory
        assert workspace.directory.name.startswith("isolation-probe-")
        assert identity.startswith("*" + state.engine.plan.profile.sid)
        state.events.append("acl_grant" if operation == "/grant:r" else "acl_remove")
        if operation == "/grant:r":
            assert identity.endswith(":(OI)(CI)(RX)")
            grants.append(workspace.directory)
        else:
            assert operation == "/remove:g" and grants == [workspace.directory]
            grants.clear()

    monkeypatch.setattr(isolation_workspace.IsolationWorkspace, "_acl", acl)

    class Inspector:
        def __init__(self, packages):
            pass

        def inspect(self, copied, name, sid):
            assert copied.parent == directory and name == profile.profile_name
            if not profile.profile_created:
                assert sid is None and not grants
                return {"status": "no_residue_observed"}
            assert sid == state.engine.plan.profile.sid
            state.events.append("inspect_residue")
            return {
                "status": "no_residue_observed"
                if profile.profile_removed and not grants
                else "residue_observed"
            }

    monkeypatch.setattr(isolation_workspace, "WindowsResidueInspector", Inspector)

    def make_worker(camera, copied_model, *, isolation):
        assert copied_model.is_relative_to(isolation.runtime)
        assert isolation.runtime.parent.parent == directory
        assert isolation.policy == state.engine.plan.profile
        worker = CameraWorker(camera, copied_model, isolation=isolation)
        workers.append(worker)
        return worker

    monkeypatch.setattr(trial, "CameraWorker", make_worker)
    return SimpleNamespace(
        trial=trial,
        state=state,
        profile=profile,
        codec=codec,
        package=package,
        directory=directory,
        workers=workers,
        grants=grants,
    )


def test_trial_prepares_inert_product_owner_and_cleans_job_policy_handles_then_profile(
    worker_trial,
):
    fixture = worker_trial
    report = fixture.trial.check(fixture.directory, fixture.package, approved=True)
    assert report["passed"] and report["finished"] and report["failures"] == []
    assert report["filter_count_verified"] == 4
    assert not fixture.state.api.filters and not fixture.state.api.sublayers
    events = fixture.state.events
    assert events.index("launch_suspended") < events.index("open")
    assert events.index("read_filter") < events.index("commit")
    assert events.index("whole_job_quiescent") < events.index("delete_filter")
    assert events.index("close") < events.index("close_owned_handles") < events.index("acl_remove")
    assert (
        events.index("acl_remove")
        < events.index("profile_delete")
        < events.index("inspect_residue")
    )
    assert events[-1] == "crypto_close"
    assert fixture.workers[0].reader is None and fixture.workers[0].started_at is None
    assert fixture.profile.profile_removed and not fixture.grants
    assert json.loads((fixture.directory / "report.json").read_text()) == report
    assert "S-1-15-" not in json.dumps(report) and "GazeMouse.Probe." not in json.dumps(report)
    assert len(list(fixture.directory.glob("*.dpapi"))) >= 3
    assert list(fixture.directory.glob("isolation-probe-*/runtime/GazeMouse-CameraWorker.exe"))
    for key in (
        "worker_resume_requested",
        "independent_suspension_attestation",
        "camera_opened",
        "camera_capture_authorized",
        "mediapipe_inference_requested",
        "network_probe_requested",
        "real_input_sent",
        "global_wfp_options_changed",
        "existing_firewall_rules_changed",
        "original_package_acl_changed",
        "application_native_gate_disabled",
        "network_privacy_verified",
        "cleanup_owner_retained",
    ):
        assert report[key] is False


@pytest.mark.parametrize("approved", [False, None, 1, "yes"])
def test_trial_approval_precedes_profile_copy_crypto_and_worker(worker_trial, approved):
    fixture = worker_trial
    report = fixture.trial.check(fixture.directory, fixture.package, approved=approved)
    assert not report["passed"] and fixture.state.events == [] and fixture.codec.calls == []
    assert fixture.workers == [] and not report["trial_copy_directory_created"]
    assert report["failures"] == [
        {"stage": "preflight", "reason": "suspended_worker_trial_requires_explicit_approval"}
    ]


def test_trial_requires_admin_before_any_system_preparation(worker_trial, monkeypatch):
    fixture = worker_trial
    monkeypatch.setattr(fixture.trial, "is_administrator", lambda: False)
    report = fixture.trial.check(fixture.directory, fixture.package, approved=True)
    assert report["failures"] == [
        {"stage": "administrator_check", "reason": "suspended_worker_trial_requires_administrator"}
    ]
    assert fixture.state.events == [] and not fixture.workers and fixture.codec.calls == []
    assert not report["trial_copy_directory_created"]


@pytest.mark.parametrize("operation", ["open", "begin", "add_filter", "commit"])
def test_preparation_error_stops_worker_and_rolls_back_before_profile_cleanup(
    worker_trial, operation
):
    fixture = worker_trial
    fixture.state.api.failure = operation
    report = fixture.trial.check(fixture.directory, fixture.package, approved=True)
    assert not report["passed"] and report["failures"]
    assert report["worker_launched"] and report["worker_stopped"] and report["pipes_closed"]
    assert report["owned_wfp_cleanup_verified"] and report["profile_removed"]
    assert not report["cleanup_owner_retained"] and not fixture.grants
    assert not fixture.state.api.filters and not fixture.state.api.sublayers


@pytest.mark.parametrize(
    "operation", ["stop", "delete_filter", "delete_sublayer", "close", "handles", "read_sublayer"]
)
def test_uncertain_cleanup_keeps_profile_acl_and_evidence(worker_trial, operation):
    fixture = worker_trial
    if operation == "handles":
        fixture.state.faults["handle_close"] = True
    elif operation == "stop":
        fixture.state.faults["stop"] = True
    else:
        fixture.state.api.failure = operation
    report = fixture.trial.check(fixture.directory, fixture.package, approved=True)
    assert not report["passed"] and report["cleanup_owner_retained"]
    assert report["profile_retained_for_review"] and not report["profile_removed"]
    assert not report["test_acl_removed"] and fixture.grants
    assert fixture.profile.retained_for_review and "profile_delete" not in fixture.state.events
    assert list(fixture.directory.glob("*.dpapi"))
    assert json.loads((fixture.directory / "report.json").read_text()) == report


def test_cancellation_during_cleanup_retains_owned_profile_without_resuming(
    worker_trial, monkeypatch
):
    fixture = worker_trial

    def interrupt():
        raise KeyboardInterrupt()

    monkeypatch.setattr(fixture.state.api, "FwpmFilterDeleteByKey0", lambda *args: interrupt())
    with pytest.raises(BaseExceptionGroup) as error:
        fixture.trial.check(fixture.directory, fixture.package, approved=True)
    assert isinstance(error.value.exceptions[0], KeyboardInterrupt)
    report = json.loads((fixture.directory / "report.json").read_text())
    assert not report["passed"] and report["cleanup_owner_retained"]
    assert fixture.profile.retained_for_review and fixture.grants
    assert "profile_delete" not in fixture.state.events


def test_original_and_cleanup_failures_are_preserved_together(worker_trial, monkeypatch):
    fixture = worker_trial
    fixture.state.faults["stop"] = True
    original = fixture.trial.CameraWorker

    def make(*args, **kwargs):
        worker = original(*args, **kwargs)
        monkeypatch.setattr(worker, "poll", lambda: (_ for _ in ()).throw(KeyboardInterrupt()))
        return worker

    monkeypatch.setattr(fixture.trial, "CameraWorker", make)
    with pytest.raises(BaseExceptionGroup) as error:
        fixture.trial.check(fixture.directory, fixture.package, approved=True)
    assert isinstance(error.value.exceptions[0], KeyboardInterrupt)
    assert isinstance(error.value.exceptions[1], RuntimeError)
    report = json.loads((fixture.directory / "report.json").read_text())
    assert not report["passed"] and report["cleanup_owner_retained"]
    assert fixture.profile.retained_for_review and fixture.grants


@pytest.mark.parametrize("blocked", ["exists", "cancelled", "unapproved"])
def test_cli_cannot_reuse_evidence_or_cancelled_launch(worker_trial, monkeypatch, blocked):
    fixture = worker_trial
    target = fixture.directory / "next"
    if blocked == "exists":
        target.mkdir()
    elif blocked == "cancelled":
        target.with_name(target.name + ".cancelled").write_text("cancelled")
    arguments = [
        "trial",
        "--package-directory",
        str(fixture.package),
        "--output-directory",
        str(target),
    ]
    if blocked != "unapproved":
        arguments.append("--allow-suspended-worker-trial")
    monkeypatch.setattr(sys, "argv", arguments)
    with pytest.raises(SystemExit) as error:
        fixture.trial.main()
    assert error.value.code == 2 and fixture.state.events == [] and not fixture.workers


def test_existing_report_is_not_overwritten(worker_trial):
    fixture = worker_trial
    report_path = fixture.directory / "report.json"
    report_path.write_text("previous evidence")
    with pytest.raises(FileExistsError):
        fixture.trial.check(fixture.directory, fixture.package, approved=True)
    assert report_path.read_text() == "previous evidence" and fixture.state.events == []


def test_one_shot_pending_read_error_can_abort_then_verify_safe_cleanup(worker_trial, monkeypatch):
    fixture = worker_trial
    original = fixture.state.api.FwpmSubLayerGetByKey0
    calls = 0

    def once(*args):
        nonlocal calls
        calls += 1
        return 5 if calls == 1 else original(*args)

    monkeypatch.setattr(fixture.state.api, "FwpmSubLayerGetByKey0", once)
    report = fixture.trial.check(fixture.directory, fixture.package, approved=True)
    assert not report["passed"] and report["worker_launched"]
    assert report["owned_wfp_cleanup_verified"] and report["profile_removed"]
    assert not fixture.state.api.filters and not fixture.grants
    assert report["failures"] == [
        {
            "stage": "prepare_suspended_worker",
            "reason": "camera_policy_sublayer_read_failed",
            "native_status": 5,
        }
    ]
    assert "commit" not in fixture.state.events and "abort" in fixture.state.events


def test_journal_read_failure_does_not_retain_a_fully_cleaned_worker_or_profile(
    worker_trial, monkeypatch
):
    fixture = worker_trial
    monkeypatch.setattr(
        fixture.trial.ProtectedPolicyJournal,
        "read",
        lambda *args: (_ for _ in ()).throw(OSError(5, "private error text")),
    )
    report = fixture.trial.check(fixture.directory, fixture.package, approved=True)
    assert not report["passed"] and not report["protected_journal_verified"]
    assert report["owned_wfp_cleanup_verified"] and report["profile_removed"]
    assert not report["cleanup_owner_retained"] and not fixture.grants
    assert "private error text" not in json.dumps(report)


@pytest.mark.parametrize("fault", ["create", "crypto", "codec_setup"])
def test_setup_failure_creates_no_policy_and_cleans_owned_profile(worker_trial, monkeypatch, fault):
    fixture = worker_trial
    if fault == "create":
        fixture.profile.failure = "create"
    elif fault == "crypto":
        fixture.codec.failure = True
    else:
        monkeypatch.setattr(
            fixture.trial,
            "WindowsJournalCodec",
            lambda: (_ for _ in ()).throw(OSError("crypto_setup")),
        )
    report = fixture.trial.check(fixture.directory, fixture.package, approved=True)
    assert not report["passed"] and report["failures"]
    assert not fixture.workers or fixture.workers[0].process.closed
    assert "open" not in fixture.state.events
    assert not fixture.state.api.filters and not fixture.state.api.sublayers and not fixture.grants
    assert report["profile_removed"] == (fault != "create")


@pytest.fixture
def network_trial(worker_trial, monkeypatch):
    fixture = worker_trial
    trial, state = fixture.trial, fixture.state
    helpers, faults = [], {}

    class Helper:
        def __init__(self, command, environment, *, isolation):
            assert isolation == state.engine.plan.profile
            if faults.get("localhost"):
                assert command[1:] == ["51001", "51002", "51003", "51004"]
                assert isolation.device is DeviceAccess.WEBCAM
            else:
                assert len(command) == 2 and command[1] in (
                    "--public-ipv4",
                    "--public-ipv6",
                    "--udp-public-ipv4",
                    "--udp-public-ipv6",
                )
            assert Path(command[0]).parent in fixture.grants
            assert "JEV_API_KEY" not in environment
            assert environment["TEMP"] == environment["TMP"] == str(state.profile.temporary)
            assert fixture.workers[0].process.suspended and len(state.api.filters) == 4
            self.command = command
            self.timestamp = datetime.now(UTC)
            self.isolation_verified = faults.get("operation") != "unverified"
            self.stopped = self.closed = False
            self.stdin, self.stdout = io.BytesIO(), io.BytesIO()
            if faults.get("localhost"):
                observations = [
                    {
                        "family": family,
                        "transport": transport,
                        "result": result,
                        "native_status": None,
                    }
                    for family, transport, result in (
                        (4, "tcp", "timeout"),
                        (6, "tcp", "timeout"),
                        (4, "udp", "sent"),
                        (6, "udp", "sent"),
                    )
                ]
                if faults.get("operation") == "connected":
                    observations[0]["result"] = "connected"
                raw = json.dumps(observations).encode()
                if faults.get("operation") == "malformed_output":
                    raw = b"private unparseable output"
                elif faults.get("operation") == "oversized_output":
                    raw = b"x" * 4097
                self.stdout = io.BytesIO(raw)

            original_read = self.stdout.read

            def read(length):
                assert self.stopped and len(state.api.filters) == 4
                state.events.append("network_read_after_job_stop")
                return original_read(length)

            self.stdout.read = read
            helpers.append(self)
            state.events.append("network_launch")
            if faults.get("operation") in ("launch", "launch_stop"):
                raise CameraLaunchCleanupError(self)

        def wait(self, *, timeout):
            assert 0 < timeout <= 8 and not self.stopped
            state.events.append("network_wait")
            if faults.get("operation") in ("wait", "wait_stop", "cancel"):
                if faults["operation"] == "cancel":
                    raise KeyboardInterrupt()
                raise TimeoutError("sensitive text must not be reported")
            return faults.get("code", 0 if faults.get("localhost") else 1)

        def stop_and_wait(self):
            assert len(state.api.filters) == 4
            state.events.append("network_stop")
            if faults.get("operation") in ("stop", "wait_stop", "launch_stop"):
                raise RuntimeError("helper whole job cleanup unconfirmed")
            self.stopped = True

        def close(self):
            assert self.stopped and len(state.api.filters) == 4
            state.events.append("network_close")
            if faults.get("operation") == "handles":
                raise OSError("helper handles unconfirmed")
            self.stdin.close()
            self.stdout.close()
            self.closed = True

    def run(command, **options):
        assert options["creationflags"] == trial.subprocess.CREATE_NO_WINDOW
        if command[0].endswith("csc.exe"):
            assert command[1:5] == ["/nologo", "/target:exe", "/platform:x64", "/debug-"]
            assert options["check"] and options["timeout"] == 30
            helper = Path(command[5].removeprefix("/out:"))
            assert helper.parent in fixture.grants
            assert Path(command[6]).name == (
                "LoopbackSocketProbe.cs" if faults.get("localhost") else "IsolationSocketProbe.cs"
            )
            state.events.append("network_compile")
            if faults.get("operation") == "compile":
                raise OSError("compile failed")
            helper.write_bytes(b"mock socket helper, never executed")
            return SimpleNamespace(returncode=0)
        assert command[1:5] == ["wfp", "show", "netevents", "file=-"]
        assert options["timeout"] == 6 and options["capture_output"] and not options["check"]
        assert helpers[-1].closed and len(state.api.filters) == 4
        assert all("appid=" not in item or item.endswith("SocketProbe.exe") for item in command)
        if faults.get("localhost"):
            port = int(
                next(item.split("=")[1] for item in command if item.startswith("remoteport="))
            )
            index = port - 51001
            assert 0 <= index < 4
            ipv6, udp = index in (1, 3), index >= 2
            address = "::1" if ipv6 else "127.0.0.1"
        else:
            mode = helpers[-1].command[1]
            ipv6 = mode.endswith("ipv6")
            udp = mode.startswith("--udp-")
            port = 53 if udp else 443
            address = "2606:4700:4700::1111" if ipv6 else "1.1.1.1"
        assert f"protocol={17 if udp else 6}" in command
        assert f"remoteport={port}" in command
        assert f"remoteaddr={address}" in command
        state.events.append("network_query")
        if faults.get("operation") == "query_unavailable":
            return SimpleNamespace(returncode=5, stdout=b"private native output")
        root = ET.fromstring(
            drop_document(
                **{
                    "header/packageSid": state.engine.plan.profile.sid,
                    "header/timeStamp": helpers[-1].timestamp.isoformat(),
                    "header/ipProtocol": "17" if udp else "6",
                    "header/remotePort": str(port),
                    "header/remoteAddrV4": address,
                    "classifyDrop/isLoopback": "true" if faults.get("localhost") else "false",
                }
            )
        )
        event = root.find("netEvents/item")
        if ipv6:
            remote = event.find("header/remoteAddrV4")
            remote.tag, remote.text = "remoteAddrV6.byteArray16", address
        connect = AuthorizationLayer.CONNECT_V6 if ipv6 else AuthorizationLayer.CONNECT_V4
        identifier = next(
            item.identifier
            for item in state.api.filters.values()
            if item.layer.uuid() == LAYERS[connect]
        )
        ET.SubElement(event.find("classifyDrop"), "filterId").text = str(identifier)
        if faults.get("operation") == "missing_drop":
            event.find("classifyDrop/filterId").text = "999999"
        if faults.get("operation") == "changed_policy":
            next(iter(state.api.filters.values())).flags |= 1
        return SimpleNamespace(returncode=0, stdout=ET.tostring(root))

    monkeypatch.setattr(trial, "WindowsCameraProcess", Helper)
    monkeypatch.setattr(trial.subprocess, "run", run)

    @contextmanager
    def local_listeners():
        assert faults.get("localhost")
        state.events.append("localhost_baseline")
        if faults.get("operation") == "baseline":
            raise RuntimeError("baseline_unavailable")
        yield (51001, 51002, 51003, 51004)

    monkeypatch.setattr(trial, "listeners", local_listeners)
    return SimpleNamespace(fixture=fixture, helpers=helpers, faults=faults)


@pytest.mark.parametrize("code", [1, 2])
def test_network_trial_requires_owned_drops_and_stops_all_helpers_before_shared_policy(
    network_trial, code
):
    model = network_trial
    fixture = model.fixture
    model.faults["code"] = code
    report = fixture.trial.check(
        fixture.directory, fixture.package, approved=True, approved_network_trial=True
    )
    assert report["passed"] and report["failures"] == []
    assert report["owned_network_drops_verified"]
    assert report["network_probes"] == {
        mode: {
            "isolated_code": code,
            "drop_evidence": {"status": "drop_observed", "matching_drops": 1},
            "status": "owned_filter_drop_observed",
        }
        for mode in ("public-ipv4", "public-ipv6", "udp-public-ipv4", "udp-public-ipv6")
    }
    assert report["network_helpers_launched"] == report["network_helpers_cleaned"] == 4
    assert all(helper.closed and helper.stopped for helper in model.helpers)
    events = fixture.state.events
    assert (
        max(index for index, event in enumerate(events) if event == "network_close")
        < events.index("stop_owned_job")
        < events.index("delete_filter")
        < events.index("acl_remove")
    )
    for key in (
        "camera_opened",
        "worker_resume_requested",
        "network_privacy_verified",
        "global_wfp_options_changed",
    ):
        assert report[key] is False
    assert json.loads((fixture.directory / "report.json").read_text()) == report
    assert "S-1-15-" not in json.dumps(report) and "private" not in json.dumps(report)


@pytest.mark.parametrize("code", [0, 3, 255])
def test_successful_traffic_or_other_errors_cannot_be_reported_as_policy_block(network_trial, code):
    model = network_trial
    fixture = model.fixture
    model.faults["code"] = code
    report = fixture.trial.check(
        fixture.directory, fixture.package, approved=True, approved_network_trial=True
    )
    assert not report["passed"] and not report["owned_network_drops_verified"]
    assert all(
        result["status"] == ("traffic_succeeded" if code == 0 else "inconclusive")
        for result in report["network_probes"].values()
    )
    assert report["owned_wfp_cleanup_verified"] and report["profile_removed"]


@pytest.mark.parametrize(
    "operation", ["compile", "unverified", "wait", "launch", "missing_drop", "query_unavailable"]
)
def test_network_error_does_not_skip_normal_helper_and_camera_cleanup(network_trial, operation):
    model = network_trial
    fixture = model.fixture
    model.faults["operation"] = operation
    report = fixture.trial.check(
        fixture.directory, fixture.package, approved=True, approved_network_trial=True
    )
    assert not report["passed"] and report["failures"]
    assert all(helper.closed and helper.stopped for helper in model.helpers)
    assert report["owned_wfp_cleanup_verified"] and report["profile_removed"]
    assert not report["cleanup_owner_retained"] and not fixture.grants
    assert "sensitive" not in json.dumps(report)


@pytest.mark.parametrize("operation", ["stop", "handles", "wait_stop", "launch_stop"])
def test_uncertain_helper_cleanup_preserves_camera_policy_profile_and_copy_acl(
    network_trial, operation
):
    model = network_trial
    fixture = model.fixture
    model.faults["operation"] = operation
    report = fixture.trial.check(
        fixture.directory, fixture.package, approved=True, approved_network_trial=True
    )
    assert not report["passed"] and report["cleanup_owner_retained"]
    assert report["network_helper_cleanup_pending"] and report["profile_retained_for_review"]
    assert len(fixture.state.api.filters) == 4 and fixture.grants
    assert (
        "stop_owned_job" not in fixture.state.events and "delete_filter" not in fixture.state.events
    )
    assert not report["worker_stopped"] and not report["owned_wfp_cleanup_verified"]


def test_changed_native_policy_during_query_rejects_evidence_and_keeps_uncertain_cleanup(
    network_trial,
):
    model = network_trial
    fixture = model.fixture
    model.faults["operation"] = "changed_policy"
    report = fixture.trial.check(
        fixture.directory, fixture.package, approved=True, approved_network_trial=True
    )
    assert not report["passed"] and not report["owned_network_drops_verified"]
    assert report["cleanup_owner_retained"] and report["profile_retained_for_review"]
    assert all(helper.closed for helper in model.helpers)
    assert "delete_filter" not in fixture.state.events


def test_network_cancellation_still_stops_helper_then_cleans_policy(network_trial):
    model = network_trial
    fixture = model.fixture
    model.faults["operation"] = "cancel"
    with pytest.raises(KeyboardInterrupt):
        fixture.trial.check(
            fixture.directory, fixture.package, approved=True, approved_network_trial=True
        )
    report = json.loads((fixture.directory / "report.json").read_text())
    assert not report["passed"] and report["owned_wfp_cleanup_verified"]
    assert report["profile_removed"] and all(helper.closed for helper in model.helpers)


@pytest.mark.parametrize("approval", [None, 1, "yes"])
def test_network_approval_is_explicit_before_any_profile_or_policy(worker_trial, approval):
    fixture = worker_trial
    report = fixture.trial.check(
        fixture.directory, fixture.package, approved=True, approved_network_trial=approval
    )
    assert not report["passed"] and fixture.state.events == [] and not fixture.workers
    assert report["failures"] == [
        {"stage": "preflight", "reason": "network_policy_trial_requires_explicit_approval"}
    ]


def test_cli_network_opt_in_alone_does_not_authorize_profile_policy_or_worker(
    worker_trial, monkeypatch
):
    fixture = worker_trial
    target = fixture.directory / "new"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "trial",
            "--allow-network-policy-trial",
            "--package-directory",
            str(fixture.package),
            "--output-directory",
            str(target),
        ],
    )
    with pytest.raises(SystemExit) as error:
        fixture.trial.main()
    assert error.value.code == 2 and not target.exists() and fixture.state.events == []


@pytest.mark.parametrize("prepared_worker", [DeviceAccess.WEBCAM], indirect=True)
def test_localhost_trial_uses_webcam_token_and_exact_live_product_policy(network_trial):
    model = network_trial
    model.faults["localhost"] = True
    fixture = model.fixture
    report = fixture.trial.check(
        fixture.directory, fixture.package, approved=True, approved_localhost_trial=True
    )
    assert report["passed"] and report["failures"] == []
    assert report["localhost_baseline_verified"] and report["owned_network_drops_verified"]
    assert report["network_helpers_launched"] == report["network_helpers_cleaned"] == 1
    assert len(report["network_probes"]) == 4
    assert all(
        item["status"] == "owned_filter_drop_observed"
        and item["drop_evidence"] == {"status": "drop_observed", "matching_drops": 1}
        for item in report["network_probes"].values()
    )
    assert all(item.closed for item in model.helpers)
    assert not fixture.state.api.filters and not fixture.grants
    assert fixture.workers[0].process.stopped and fixture.workers[0].reader is None
    assert report["device_access"] == "webcam"
    assert not any(
        report[key]
        for key in (
            "camera_opened",
            "worker_resume_requested",
            "mediapipe_inference_requested",
            "real_input_sent",
            "public_address_probe_requested",
            "global_wfp_options_changed",
            "application_native_gate_disabled",
            "network_privacy_verified",
        )
    )
    assert "S-1-15-" not in json.dumps(report)
    assert json.loads((fixture.directory / "report.json").read_text()) == report


@pytest.mark.parametrize("prepared_worker", [DeviceAccess.WEBCAM], indirect=True)
@pytest.mark.parametrize(
    "operation",
    [
        "compile",
        "baseline",
        "unverified",
        "wait",
        "launch",
        "missing_drop",
        "query_unavailable",
        "connected",
        "malformed_output",
        "oversized_output",
    ],
)
def test_localhost_failures_cannot_activate_capture_and_still_clean_owned_resources(
    network_trial, operation
):
    model = network_trial
    model.faults.update(localhost=True, operation=operation)
    fixture = model.fixture
    report = fixture.trial.check(
        fixture.directory, fixture.package, approved=True, approved_localhost_trial=True
    )
    assert not report["passed"] and report["failures"]
    assert all(item.closed and item.stopped for item in model.helpers)
    assert report["owned_wfp_cleanup_verified"] and report["profile_removed"]
    assert not report["cleanup_owner_retained"] and not fixture.grants
    assert not report["worker_resume_requested"] and not report["network_privacy_verified"]
    if operation == "connected":
        assert report["network_probes"]["localhost-tcp-ipv4"]["status"] == "traffic_succeeded"
    assert "private" not in json.dumps(report)


@pytest.mark.parametrize("prepared_worker", [DeviceAccess.WEBCAM], indirect=True)
@pytest.mark.parametrize("operation", ["stop", "handles", "wait_stop", "launch_stop"])
def test_localhost_uncertain_helper_retains_policy_profile_and_trial_acl(network_trial, operation):
    model = network_trial
    model.faults.update(localhost=True, operation=operation)
    fixture = model.fixture
    report = fixture.trial.check(
        fixture.directory, fixture.package, approved=True, approved_localhost_trial=True
    )
    assert not report["passed"] and report["cleanup_owner_retained"]
    assert report["network_helper_cleanup_pending"] and report["profile_retained_for_review"]
    assert len(fixture.state.api.filters) == 4 and fixture.grants
    assert "delete_filter" not in fixture.state.events and not report["worker_resume_requested"]


@pytest.mark.parametrize("approval", [None, 1, "yes"])
def test_localhost_approval_must_be_explicit_before_any_preparation(worker_trial, approval):
    fixture = worker_trial
    report = fixture.trial.check(
        fixture.directory, fixture.package, approved=True, approved_localhost_trial=approval
    )
    assert not report["passed"] and fixture.state.events == [] and not fixture.workers
    assert report["failures"] == [
        {"stage": "preflight", "reason": "localhost_policy_trial_requires_explicit_approval"}
    ]


def test_public_and_localhost_trials_cannot_share_or_expand_approval(worker_trial):
    fixture = worker_trial
    report = fixture.trial.check(
        fixture.directory,
        fixture.package,
        approved=True,
        approved_network_trial=True,
        approved_localhost_trial=True,
    )
    assert not report["passed"] and fixture.state.events == [] and not fixture.workers
    assert report["failures"] == [
        {"stage": "preflight", "reason": "network_policy_trial_modes_must_be_separate"}
    ]


def test_localhost_trial_rejects_a_substituted_non_webcam_workspace_before_policy(
    worker_trial, monkeypatch
):
    fixture = worker_trial
    original = fixture.trial.IsolationWorkspace
    monkeypatch.setattr(
        fixture.trial, "IsolationWorkspace", lambda package, work, **kw: original(package, work)
    )
    report = fixture.trial.check(
        fixture.directory, fixture.package, approved=True, approved_localhost_trial=True
    )
    assert (
        not report["passed"]
        and report["failures"][0]["reason"] == "localhost_policy_trial_requires_webcam_profile"
    )
    assert "open" not in fixture.state.events and not fixture.workers
    assert report["profile_removed"] and not fixture.grants


@pytest.mark.parametrize(
    "flags",
    [
        ["--allow-localhost-policy-trial"],
        [
            "--allow-suspended-worker-trial",
            "--allow-localhost-policy-trial",
            "--allow-network-policy-trial",
        ],
    ],
)
def test_cli_localhost_approval_does_not_create_implicit_or_combined_authority(
    worker_trial, monkeypatch, flags
):
    fixture = worker_trial
    target = fixture.directory / "new"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "trial",
            *flags,
            "--package-directory",
            str(fixture.package),
            "--output-directory",
            str(target),
        ],
    )
    with pytest.raises(SystemExit) as error:
        fixture.trial.main()
    assert error.value.code == 2 and not target.exists() and fixture.state.events == []
