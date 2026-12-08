import importlib.util
import json
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from gaze_mouse.isolation_state import STATE_FILE, read_state


@pytest.mark.parametrize("grant_fails", [False, True])
def test_probe_commits_journal_before_profile_and_acl_changes(tmp_path, monkeypatch, grant_fails):
    module = load_probe()
    monkeypatch.setattr(module, "__file__", str(tmp_path / "scripts/appcontainer_probe.py"))
    monkeypatch.setattr(module.sys, "argv", ["probe", "--allow-temporary-profile"])

    def current():
        trial = next((tmp_path / "work").iterdir())
        return read_state(trial / STATE_FILE)["phase"]

    class Api:
        profile_created = profile_removed = False

        @contextmanager
        def profile(self, name):
            assert current() == "profile_creating"
            self.profile_created = True
            try:
                yield None
            finally:
                self.profile_removed = True

        def sid_text(self, sid):
            return "S-1-15-2-123-456-789"

        def run(self, *args):
            assert current() == "active"
            return 17

    class Listener:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def bind(self, *args):
            pass

        def listen(self, *args):
            pass

        def getsockname(self):
            return "127.0.0.1", 12345

    def run(arguments, **kwargs):
        if "/grant:r" in arguments:
            assert current() == "acl_granting"
            if grant_fails:
                raise OSError("simulated grant failure")
        elif "/remove:g" in arguments:
            assert current() in {"acl_granting", "active"}
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(module, "WindowsContainer", Api)
    monkeypatch.setattr(module.socket, "socket", lambda *args: Listener())
    monkeypatch.setattr(module.subprocess, "run", run)
    assert module.main() == (1 if grant_fails else 0)
    assert current() == ("acl_removed" if grant_fails else "complete")


def load_probe():
    spec = importlib.util.spec_from_file_location(
        "appcontainer_probe", Path(__file__).resolve().parents[1] / "scripts/appcontainer_probe.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    ("baseline", "isolated", "denied"),
    [
        (0, 17, True),
        (0, 0, False),
        (0, 34, False),
        (0, 51, False),
        (17, 17, False),
        (0, 1, False),
        (0, 16, False),
        (None, None, False),
    ],
)
def test_only_permission_denied_with_working_baseline_counts(baseline, isolated, denied):
    report = load_probe().summarize(baseline, isolated)
    assert report["loopback_access_denied"] is denied
    # Even successful loopback isolation is not a camera/runtime privacy certification.
    assert report["network_privacy_verified"] is False
    assert report["camera_capture_authorized"] is False


@pytest.mark.parametrize("body_fails", [False, True])
def test_only_created_profile_is_removed_even_after_probe_error(body_fails):
    module = load_probe()
    events = []
    api = module.WindowsContainer.__new__(module.WindowsContainer)
    api._used = False
    api.userenv = SimpleNamespace(
        CreateAppContainerProfile=lambda *args: events.append("create") or 0,
        DeleteAppContainerProfile=lambda name: events.append(("delete", name)) or 0,
    )
    api.security = SimpleNamespace(FreeSid=lambda sid: events.append("free"))
    try:
        with api.profile("unique-owned-probe"):
            events.append("probe")
            if body_fails:
                raise RuntimeError("probe failed")
    except RuntimeError:
        assert body_fails
    assert events == ["create", "probe", "free", ("delete", "unique-owned-probe")]
    assert api.profile_created is True
    assert api.profile_removed is True


def test_failed_profile_creation_never_reuses_or_deletes_existing_profile():
    module = load_probe()
    events = []
    api = module.WindowsContainer.__new__(module.WindowsContainer)
    api._used = False
    api.userenv = SimpleNamespace(
        CreateAppContainerProfile=lambda *args: -2147024713,
        DeleteAppContainerProfile=lambda name: events.append("delete"),
    )
    api.security = SimpleNamespace(FreeSid=lambda sid: events.append("free"))
    with pytest.raises(OSError, match="create_profile"):
        with api.profile("existing-profile"):
            pytest.fail("Must not enter the profile after failed creation")
    assert events == []


def test_profile_cleanup_failure_is_not_silently_reported_as_success():
    module = load_probe()
    api = module.WindowsContainer.__new__(module.WindowsContainer)
    api._used = False
    api.userenv = SimpleNamespace(
        CreateAppContainerProfile=lambda *args: 0,
        DeleteAppContainerProfile=lambda name: -1,
    )
    api.security = SimpleNamespace(FreeSid=lambda sid: None)
    with pytest.raises(OSError, match="delete_profile"):
        with api.profile("owned-probe"):
            pass
    assert api.profile_created is True
    assert api.profile_removed is False


def test_unconfirmed_shutdown_retains_owned_profile_for_review_without_deletion():
    module = load_probe()
    events = []
    api = module.WindowsContainer.__new__(module.WindowsContainer)
    api._used = False
    api.userenv = SimpleNamespace(
        CreateAppContainerProfile=lambda *args: 0,
        DeleteAppContainerProfile=lambda name: pytest.fail(
            "Do not remove while stop is unconfirmed"
        ),
    )
    api.security = SimpleNamespace(FreeSid=lambda sid: events.append("free"))
    with api.profile("owned-probe"):
        api.retain_for_review()
    assert events == ["free"] and api.profile_created and not api.profile_removed


def test_explicit_profile_flag_required_before_any_changes(monkeypatch):
    module = load_probe()
    monkeypatch.setattr(module.sys, "argv", ["appcontainer_probe.py"])
    monkeypatch.setattr(module.tempfile, "mkdtemp", lambda **kwargs: pytest.fail("No file changes"))
    with pytest.raises(SystemExit) as error:
        module.main()
    assert error.value.code == 2


def test_synthetic_cli_requires_network_check_before_creating_files(monkeypatch):
    module = load_probe()
    monkeypatch.setattr(
        module.sys,
        "argv",
        ["appcontainer_probe.py", "--allow-temporary-profile", "--synthetic-runtime-check"],
    )
    monkeypatch.setattr(module.tempfile, "mkdtemp", lambda **kwargs: pytest.fail("No file changes"))
    with pytest.raises(SystemExit) as error:
        module.main()
    assert error.value.code == 2


def test_native_only_cli_dispatches_without_network_or_legacy_probes(monkeypatch):
    module = load_probe()
    paths = [Path("dist/new/GazeMouse-CameraProbe"), Path("native.dll"), Path("opencv.dll")]
    arguments = ["probe", "--allow-temporary-profile", "--native-runtime-only"]
    for flag, path in zip(("--runtime-directory", "--native-library", "--opencv-library"), paths):
        arguments.extend((flag, str(path)))
    monkeypatch.setattr(module.sys, "argv", arguments)
    calls = []
    monkeypatch.setattr(module, "native_synthetic_trial", lambda *args: calls.append(args) or 0)
    monkeypatch.setattr(module.socket, "socket", lambda *a: pytest.fail("No socket probes"))
    monkeypatch.setattr(module.tempfile, "mkdtemp", lambda **kw: pytest.fail("No legacy trial"))
    assert module.main() == 0 and calls == [tuple(paths)]
    monkeypatch.setattr(module.sys, "argv", arguments + ["--public-tcp-check"])
    with pytest.raises(SystemExit) as error:
        module.main()
    assert error.value.code == 2 and len(calls) == 1


@pytest.mark.parametrize(
    "flag, mode", [("--native-loopback-check", "LOOPBACK"), ("--native-camera-check", "CAMERA")]
)
def test_extended_native_modes_are_explicit_and_cannot_mix_with_legacy_probes(
    monkeypatch, flag, mode
):
    module = load_probe()
    args = [
        "probe",
        "--allow-temporary-profile",
        flag,
        "--runtime-directory",
        "dist/new/GazeMouse-CameraProbe",
        "--native-library",
        "native.dll",
        "--opencv-library",
        "opencv.dll",
    ]
    calls = []
    monkeypatch.setattr(module.sys, "argv", args)
    monkeypatch.setattr(module, "native_synthetic_trial", lambda *a, **kw: calls.append(kw) or 0)
    assert module.main() == 0
    assert calls == [{"mode": getattr(module.NativeTrialMode, mode)}]
    monkeypatch.setattr(module.sys, "argv", args + ["--public-tcp-check"])
    with pytest.raises(SystemExit):
        module.main()
    assert len(calls) == 1


@pytest.mark.parametrize(
    "scenario", ["success", "inference_failure", "shutdown_failure", "acl_failure", "residue"]
)
def test_native_only_trial_copies_candidate_and_confirms_cleanup(monkeypatch, tmp_path, scenario):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    import native_runtime

    import gaze_mouse.windows_residue

    module = load_probe()
    monkeypatch.setattr(module, "__file__", str(tmp_path / "scripts/appcontainer_probe.py"))
    source = tmp_path / "dist/new/GazeMouse-CameraProbe"
    loader = source / "_internal/mediapipe/tasks/c/libmediapipe.dll"
    loader.parent.mkdir(parents=True)
    loader.write_bytes(b"original wheel")
    model = source / "_internal/models/face_landmarker.task"
    model.parent.mkdir()
    model.write_bytes(b"synthetic test model")
    (source / "GazeMouse-CameraProbe.exe").write_bytes(b"test executable")
    library, opencv = tmp_path / "native.dll", tmp_path / "opencv_world4120.dll"
    library.write_bytes(b"new candidate")
    opencv.write_bytes(b"new OpenCV")
    sha256 = native_runtime._sha256
    hashes = {"library_sha256": sha256(library), "opencv_sha256": sha256(opencv)}
    monkeypatch.setattr(native_runtime, "inspect_candidate", lambda *args: hashes)
    monkeypatch.setattr(
        native_runtime,
        "_sha256",
        lambda path: (
            "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff"
            if path == model
            else sha256(path)
        ),
    )
    monkeypatch.setenv("SystemRoot", str(tmp_path / "Windows"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(module.socket, "socket", lambda *a: pytest.fail("No network probes"))
    events = []

    class Api:
        profile_created = profile_removed = retained_for_review = False
        last_child_stopped = False

        @contextmanager
        def profile(self, name):
            events.append("profile_created")
            self.profile_created = True
            try:
                yield object()
            finally:
                if not self.retained_for_review:
                    self.profile_removed = True
                    events.append("profile_removed")

        def sid_text(self, sid):
            assert not isinstance(sid, str)
            return "S-1-15-2-123"

        def retain_for_review(self):
            events.append("retain")
            self.retained_for_review = True

    monkeypatch.setattr(module, "WindowsContainer", Api)

    def run(arguments, **kwargs):
        assert Path(arguments[0]).name == "icacls.exe"
        directory = Path(arguments[1])
        assert directory.parent == tmp_path / "work" and directory.name.startswith(
            "isolation-probe-"
        )
        phase = read_state(directory / STATE_FILE)["phase"]
        if "/grant:r" in arguments:
            assert phase == "acl_granting"
            assert arguments[-1] == "*S-1-15-2-123:(OI)(CI)(RX)"
            events.append("grant")
        else:
            assert arguments[-2:] == ["/remove:g", "*S-1-15-2-123"]
            events.append("remove_acl")
            if scenario == "acl_failure":
                raise OSError("simulated ACL failure")

    monkeypatch.setattr(module.subprocess, "run", run)

    def synthetic(api, sid, directory, report, *, native_sha256):
        assert (
            directory / "runtime/_internal/mediapipe/tasks/c/libmediapipe.dll"
        ).read_bytes() == b"new candidate"
        assert native_sha256 == hashes["library_sha256"]
        events.append("isolated_inference")
        api.last_child_stopped = scenario != "shutdown_failure"
        if scenario in {"shutdown_failure", "inference_failure"}:
            raise RuntimeError("simulated isolated inference failure")
        report.update(synthetic_runtime_passed=True, loaded_native_verified=True)

    monkeypatch.setattr(module, "synthetic_runtime_check", synthetic)
    monkeypatch.setattr(
        gaze_mouse.windows_residue,
        "WindowsResidueInspector",
        lambda packages: SimpleNamespace(
            inspect=lambda *args: {
                "status": "residue_observed" if scenario == "residue" else "no_residue_observed"
            }
        ),
    )
    assert module.native_synthetic_trial(source, library, opencv) == (
        0 if scenario == "success" else 1
    )
    directory = next((tmp_path / "work").iterdir())
    report = json.loads((directory / "report.json").read_text(encoding="utf-8"))
    retained = scenario in {"shutdown_failure", "acl_failure"}
    assert report["cleanup_owner_retained"] is retained
    assert report["profile_removed"] is (not retained)
    assert report["network_probe_requested"] is False
    assert report["camera_opened"] is False and report["real_input_sent"] is False
    assert report["network_privacy_verified"] is False
    assert loader.read_bytes() == b"original wheel"
    assert events.count("isolated_inference") == 1
    if scenario == "shutdown_failure":
        assert "remove_acl" not in events
    assert read_state(directory / STATE_FILE)["phase"] == ("active" if retained else "complete")


def test_missing_profile_temp_never_runs_or_creates_a_fallback(monkeypatch, tmp_path):
    module = load_probe()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    profile = tmp_path / "Packages/owned-probe/AC"
    profile.mkdir(parents=True)
    api = SimpleNamespace(
        profile_name="owned-probe",
        profile_folder=lambda sid: profile,
        run=lambda *args, **kwargs: pytest.fail("Must not execute without profile temp"),
    )
    evidence = {"public_ipv4_access_denied": True, "isolation_token_checked": True}
    with pytest.raises(RuntimeError, match="profile_temp_missing"):
        module.synthetic_runtime_check(api, None, tmp_path, evidence)
    assert list(profile.iterdir()) == []


@pytest.mark.parametrize(
    "evidence", [{}, {"public_ipv4_access_denied": True}, {"isolation_token_checked": True}]
)
def test_runtime_not_started_without_both_isolation_checks(evidence, tmp_path):
    module = load_probe()
    api = SimpleNamespace(profile_folder=lambda sid: pytest.fail("No runtime access"))
    with pytest.raises(RuntimeError, match="requires_prior"):
        module.synthetic_runtime_check(api, None, tmp_path, evidence)


@pytest.mark.parametrize(
    "mutation",
    [
        {},
        {"frames_received": 29},
        {"camera_opened": True},
        {"real_input_sent": True},
        {"timestamps_match": False},
        {"appcontainer_token_verified": False},
        {"network_privacy_verified": True},
    ],
)
def test_synthetic_report_requires_full_blank_frame_evidence(mutation):
    report = {
        "mediapipe_version": "0.10.35",
        "frames_submitted": 30,
        "frames_received": 30,
        "timestamps_match": True,
        "all_blank_frames_rejected": True,
        "camera_opened": False,
        "real_input_sent": False,
        "appcontainer_token_verified": True,
        "network_privacy_verified": False,
    }
    report.update(mutation)
    assert load_probe().validate_synthetic_report(report) is (not mutation)


def test_runtime_report_cannot_be_written_outside_its_owned_profile(monkeypatch, tmp_path):
    module = load_probe()
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    api = SimpleNamespace(
        profile_name="owned-probe",
        profile_folder=lambda sid: tmp_path,
        run=lambda *args, **kwargs: pytest.fail("Must not execute with an unowned temp path"),
    )
    evidence = {"public_ipv4_access_denied": True, "isolation_token_checked": True}
    with pytest.raises(RuntimeError, match="unexpected_profile_path"):
        module.synthetic_runtime_check(api, None, tmp_path, evidence)


@pytest.mark.parametrize(
    "result", ["valid", "bad_json", "bad_encoding", "missing", "exit_failure", "invalid"]
)
@pytest.mark.parametrize("native", [False, True])
def test_synthetic_runtime_environment_and_failure_reporting(monkeypatch, tmp_path, result, native):
    module = load_probe()
    local = tmp_path / "local"
    profile = local / "Packages/owned-probe/AC"
    temporary = profile / "Temp"
    temporary.mkdir(parents=True)
    directory = tmp_path / "trial"
    directory.mkdir()
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "user"))
    monkeypatch.setenv("SystemRoot", str(tmp_path / "Windows"))
    monkeypatch.setenv("JEV_API_KEY", "must-not-be-inherited")
    evidence = module.summarize(0, 34)
    evidence.update(public_ipv4_access_denied=True, isolation_token_checked=True)
    calls = []

    def run(executable, arguments, sid, *, timeout_ms, environment, log_path):
        calls.append(executable)
        assert executable == directory / "runtime/GazeMouse-CameraProbe.exe"
        assert arguments == [
            "--report",
            str(temporary / "gaze-synthetic.json"),
            "--profile-sid",
            "S-1-15-2-123",
        ] + (["--expected-native-sha256", "a" * 64] if native else [])
        assert timeout_ms == 30000
        # Pass host base paths once; Windows redirects them during process creation.
        assert environment == {
            "SystemRoot": str(tmp_path / "Windows"),
            "WINDIR": str(tmp_path / "Windows"),
            "PATH": str(tmp_path / "Windows/System32"),
            "LOCALAPPDATA": str(local),
            "USERPROFILE": str(tmp_path / "user"),
            "TEMP": str(temporary),
            "TMP": str(temporary),
        }
        log_path.write_bytes(b"x" * 9000)
        output = Path(arguments[1])
        if result == "bad_json":
            output.write_text("{unfinished", encoding="utf-8")
        elif result == "bad_encoding":
            output.write_bytes(b"\xff")
        elif result != "missing":
            output.write_text(
                json.dumps(
                    {
                        "mediapipe_version": "0.10.35",
                        "frames_submitted": 30,
                        "frames_received": 29 if result == "invalid" else 30,
                        "timestamps_match": True,
                        "all_blank_frames_rejected": True,
                        "camera_opened": False,
                        "real_input_sent": False,
                        "appcontainer_token_verified": True,
                        "network_privacy_verified": False,
                        **(
                            {"native_library_sha256": "a" * 64, "loaded_native_verified": True}
                            if native
                            else {}
                        ),
                    }
                ),
                encoding="utf-8",
            )
        return 1 if result == "exit_failure" else 0

    api = SimpleNamespace(
        profile_name="owned-probe",
        profile_folder=lambda sid: profile,
        sid_text=lambda sid: "S-1-15-2-123",
        run=run,
    )
    kwargs = {"native_sha256": "a" * 64} if native else {}
    if result == "valid":
        module.synthetic_runtime_check(api, None, directory, evidence, **kwargs)
        assert evidence["synthetic_runtime_passed"] is True
        assert evidence["synthetic_frames_received"] == 30
        assert evidence["mediapipe_started"] is True
    else:
        with pytest.raises(RuntimeError, match="synthetic_runtime"):
            module.synthetic_runtime_check(api, None, directory, evidence, **kwargs)
        assert evidence.get("synthetic_runtime_passed") is not True
        assert evidence["mediapipe_started"] is None
    assert len(calls) == 1  # No uncontained retry on failure.
    assert evidence["network_privacy_verified"] is False
    assert evidence["camera_capture_authorized"] is False
    assert (directory / "synthetic-runtime.log").read_bytes() == b"x" * 8192


@pytest.mark.parametrize(
    "scenario",
    [
        "success",
        "not_container",
        "has_capabilities",
        "timeout",
        "stop_error",
        "job_error",
        "callback_error",
    ],
)
def test_native_launcher_checks_token_before_resume_and_always_closes_handles(
    tmp_path, scenario, monkeypatch
):
    module = load_probe()
    api = module.WindowsContainer.__new__(module.WindowsContainer)
    events = []
    state = {"resumed": False, "stopped": False}

    class Job:
        def __enter__(self):
            return self

        def bind_startup(self, attributes):
            events.append("bind_job")
            if scenario == "job_error":
                raise RuntimeError("bind_failed")

        def terminate(self):
            events.append("terminate_job")

        def wait_empty(self):
            events.append("job_empty")

        def __exit__(self, *_):
            events.append("close_job")

    monkeypatch.setattr(module, "WindowsJob", Job)

    def initialize(attributes, count, flags, size):
        assert count == 2  # AppContainer and atomic job binding, no standard handles.
        size._obj.value = 64
        return True

    def create(*args):
        events.append("create_suspended")
        assert args[5] & 4  # CREATE_SUSPENDED
        args[-1]._obj.process = 100
        args[-1]._obj.thread = 101
        return True

    def open_token(process, access, token):
        token._obj.value = 102
        return True

    def token_header(token, kind):
        events.append(("token", kind))
        if kind == 29:
            return 0 if scenario == "not_container" else 1
        return 1 if scenario == "has_capabilities" else 0

    def resume(thread):
        events.append("resume")
        state["resumed"] = True
        return 1

    def wait(process, timeout):
        finished = state["stopped"] or (state["resumed"] and scenario == "success")
        return 0 if finished else 258

    def terminate(process, code):
        events.append("terminate_owned")
        if scenario == "stop_error":
            raise RuntimeError("termination_failed")
        state["stopped"] = True
        return True

    def exit_code(process, code):
        code._obj.value = 0
        return True

    api.kernel = SimpleNamespace(
        InitializeProcThreadAttributeList=initialize,
        UpdateProcThreadAttribute=lambda *args: True,
        CreateProcessW=create,
        ResumeThread=resume,
        WaitForSingleObject=wait,
        TerminateProcess=terminate,
        GetExitCodeProcess=exit_code,
        CloseHandle=lambda handle: events.append(("close", getattr(handle, "value", handle))),
        DeleteProcThreadAttributeList=lambda attributes: events.append("delete_attributes"),
    )
    api.security = SimpleNamespace(OpenProcessToken=open_token)
    api.token_header = token_header

    def on_started():
        events.append("ipc")
        if scenario == "callback_error":
            raise RuntimeError("ipc_failed")

    if scenario == "success":
        assert api.run(tmp_path / "probe.exe", [], None, on_started=on_started) == 0
    else:
        expected = {
            "not_container": "unexpected_isolation_token",
            "has_capabilities": "unexpected_isolation_token",
            "timeout": "isolated_probe_did_not_finish",
            "stop_error": "termination_failed",
            "job_error": "bind_failed",
            "callback_error": "ipc_failed",
        }[scenario]
        with pytest.raises(RuntimeError, match=expected):
            api.run(tmp_path / "probe.exe", [], None, on_started=on_started)
    if scenario in {"not_container", "has_capabilities", "job_error"}:
        assert "resume" not in events
        assert "ipc" not in events
    else:
        assert events.index(("token", 30)) < events.index("resume")
        assert events.index("resume") < events.index("ipc")
    if scenario == "job_error":
        assert "create_suspended" not in events
        assert events[-2:] == ["delete_attributes", "close_job"]
    else:
        assert events[-4:] == [("close", 101), ("close", 100), "delete_attributes", "close_job"]
    if scenario != "job_error":
        assert events.index("bind_job") < events.index("create_suspended")
        assert events.index("create_suspended") < events.index(("token", 29))
        assert ("close", 102) in events
    assert ("terminate_owned" in events) is (scenario not in {"success", "job_error"})
    assert api.last_child_stopped is (scenario not in {"stop_error", "job_error"})


@pytest.mark.parametrize("rejected", [False, True])
def test_webcam_policy_is_verified_while_suspended_and_job_empty_before_success(
    tmp_path, monkeypatch, rejected
):
    module = load_probe()
    api = module.WindowsContainer.__new__(module.WindowsContainer)
    events, state = [], {"finished": False}
    policy = module.AppContainerPolicy("S-1-15-2-123", module.DeviceAccess.WEBCAM)
    api.sid_text = lambda _: policy.sid

    def initialize(attributes, count, flags, size):
        size._obj.value = 64
        return True

    def create(*args):
        events.append("create_suspended")
        args[-1]._obj.process, args[-1]._obj.thread = 100, 101
        return True

    def verify(handle):
        assert handle == 100
        events.append("verify")
        if rejected:
            raise RuntimeError("wrong_webcam_token")

    @contextmanager
    def bound(self, attributes, kernel):
        assert self == policy
        events.append("bind_webcam")
        yield SimpleNamespace(verify=verify)

    class Job:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            events.append("close_job")

        def bind_startup(self, attributes):
            events.append("bind_job")

        def terminate(self):
            state["finished"] = True
            events.append("terminate_job")

        def wait_empty(self):
            events.append("job_empty")

    def resume(handle):
        events.append("resume")
        state["finished"] = True
        return 1

    def terminate(*args):
        state["finished"] = True
        events.append("terminate_process")
        return True

    def exit_code(handle, code):
        code._obj.value = 0
        return True

    api.kernel = SimpleNamespace(
        InitializeProcThreadAttributeList=initialize,
        DeleteProcThreadAttributeList=lambda *_: None,
        CreateProcessW=create,
        ResumeThread=resume,
        WaitForSingleObject=lambda *_: 0 if state["finished"] else 258,
        TerminateProcess=terminate,
        GetExitCodeProcess=exit_code,
        CloseHandle=lambda *_: True,
    )
    monkeypatch.setattr(module, "WindowsJob", Job)
    monkeypatch.setattr(module.AppContainerPolicy, "bind_startup", bound)
    if rejected:
        with pytest.raises(RuntimeError, match="wrong_webcam_token"):
            api.run(tmp_path / "probe.exe", [], None, policy=policy)
        assert "resume" not in events
    else:
        assert api.run(tmp_path / "probe.exe", [], None, policy=policy) == 0
        assert events.index("create_suspended") < events.index("verify") < events.index("resume")
    assert events.index("terminate_job") < events.index("job_empty") < events.index("close_job")
    assert api.last_child_stopped is True


@pytest.mark.parametrize("mode_name", ["LOOPBACK", "CAMERA"])
@pytest.mark.parametrize("damage", [None, "phase", "denial", "metrics"])
def test_extended_report_needs_all_three_denial_phases_and_consistent_camera_counts(
    monkeypatch, mode_name, damage
):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    module = load_probe()
    mode = getattr(module.NativeTrialMode, mode_name)
    denied = [
        {
            "family": family,
            "transport": transport,
            "result": "access_denied",
            "native_status": 10013,
        }
        for family, transport in [(4, "tcp"), (6, "tcp"), (4, "udp"), (6, "udp")]
    ]
    report = {
        "mediapipe_version": "0.10.35",
        "frames_submitted": 30,
        "frames_received": 30,
        "timestamps_match": True,
        "all_blank_frames_rejected": True,
        "camera_opened": mode is module.NativeTrialMode.CAMERA,
        "real_input_sent": False,
        "appcontainer_token_verified": True,
        "network_privacy_verified": False,
        "native_library_sha256": "a" * 64,
        "loaded_native_verified": True,
        "loopback_access_denial_verified": True,
        "loopback_checks": {
            phase: [dict(item) for item in denied]
            for phase in ("before_native", "native_active", "after_native")
        },
    }
    if mode is module.NativeTrialMode.CAMERA:
        report.update(
            real_face_tracking_observed=True,
            camera_metrics={
                "frames_read": 10,
                "frames_submitted": 10,
                "callbacks": 9,
                "tracked_callbacks": 8,
                "resolution": [1280, 720],
                "callback_fps": 25.0,
                "callback_latency_median_ms": 20.0,
            },
        )
    if damage == "phase":
        report["loopback_checks"].pop("native_active")
    elif damage == "denial":
        report["loopback_checks"]["after_native"][-1]["native_status"] = 10065
    elif damage == "metrics":
        if mode is module.NativeTrialMode.CAMERA:
            report["camera_metrics"]["tracked_callbacks"] = 11
        else:
            report["loopback_access_denial_verified"] = False
    assert module.validate_synthetic_report(report, native_sha256="a" * 64, mode=mode) is (
        damage is None
    )


@pytest.mark.parametrize(
    "outcome", ["timeout_stopped", "timeout_running", "other_error", "finished"]
)
def test_lifecycle_pass_requires_expected_timeout_and_confirmed_child_exit(outcome, tmp_path):
    module = load_probe()

    def run(executable, arguments, sid, *, timeout_ms):
        assert arguments == ["--idle"] and timeout_ms == 200
        if outcome == "other_error":
            raise RuntimeError("failed_to_stop")
        if outcome != "finished":
            raise RuntimeError("isolated_probe_did_not_finish")
        return 0

    api = SimpleNamespace(run=run, last_child_stopped=outcome == "timeout_stopped")
    if outcome == "timeout_stopped":
        assert module.check_timeout_cleanup(api, tmp_path / "probe.exe", None) == {
            "isolated_timeout_cleanup_passed": True
        }
    else:
        with pytest.raises(RuntimeError):
            module.check_timeout_cleanup(api, tmp_path / "probe.exe", None)
