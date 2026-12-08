import builtins
import importlib.util
import io
import json
import subprocess
import sys
import threading
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from gaze_mouse import camera_device_check
from gaze_mouse.windows_isolation import DeviceAccess, IsolationError


def device_report():
    return {
        "check_kind": "isolated-camera-device",
        "appcontainer_token_verified": True,
        "camera_opened": True,
        "frames_received": 2,
        "resolution": [1280, 720],
        "backend": "MSMF",
        "backends_attempted": ["MSMF"],
        "mediapipe_inference_requested": False,
        "network_probe_requested": False,
        "real_input_sent": False,
    }


def script():
    path = Path(__file__).resolve().parents[1] / "scripts/check_camera_device.py"
    spec = importlib.util.spec_from_file_location("check_camera_device", path)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


def test_unverified_token_never_imports_opencv_or_opens_device(monkeypatch):
    def reject():
        raise IsolationError("unexpected_isolation_token")

    monkeypatch.setattr(
        camera_device_check,
        "AppContainerPolicy",
        lambda sid, device: SimpleNamespace(verify_current_process=reject),
    )
    original_import = builtins.__import__

    def guarded(name, *args, **kwargs):
        if name in {"cv2", "mediapipe"}:
            pytest.fail("No native camera library before token verification")
        return original_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guarded)
    with pytest.raises(IsolationError):
        camera_device_check.inspect_device(0, "unused", threading.Event())


@pytest.mark.parametrize("fault", [None, "open", "fallback", "read", "read_exception", "cancel"])
def test_bounded_capture_only_returns_metadata_and_always_releases(monkeypatch, fault):
    events = []
    stop = threading.Event()
    monkeypatch.setattr(
        camera_device_check,
        "AppContainerPolicy",
        lambda sid, device: SimpleNamespace(
            verify_current_process=lambda: events.append(("verified", device))
        ),
    )
    clock = iter(
        [100, 100, 100, 100.1, 100.2, 108] if fault == "fallback" else [100, 100, 100.1, 100.2, 108]
    )
    monkeypatch.setattr(camera_device_check.time, "monotonic", lambda: next(clock))

    def read():
        if fault == "read_exception":
            raise RuntimeError("camera_read_failed")
        if fault == "cancel":
            stop.set()
        return (False, None) if fault == "read" else (True, SimpleNamespace(shape=(720, 1280, 3)))

    active = SimpleNamespace(backend=None)

    def open_camera(camera, backend):
        active.backend = backend
        events.append(("open", camera, backend))
        return capture

    capture = SimpleNamespace(
        isOpened=lambda: fault != "open" and not (fault == "fallback" and active.backend == 1400),
        set=lambda key, value: events.append((key, value)),
        read=read,
        release=lambda: events.append("release"),
    )
    monkeypatch.setitem(
        sys.modules,
        "cv2",
        SimpleNamespace(
            CAP_MSMF=1400,
            CAP_DSHOW=700,
            CAP_PROP_FRAME_WIDTH=3,
            CAP_PROP_FRAME_HEIGHT=4,
            CAP_PROP_FPS=5,
            VideoCapture=open_camera,
        ),
    )
    if fault == "read_exception":
        with pytest.raises(RuntimeError, match="camera_read_failed"):
            camera_device_check.inspect_device(0, "unused", stop)
    else:
        report = camera_device_check.inspect_device(0, "unused", stop)
        expected = device_report()
        if fault == "open":
            expected.update(
                camera_opened=False,
                frames_received=0,
                resolution=None,
                failure_stage="camera_open",
                backend=None,
                backends_attempted=["MSMF", "DSHOW"],
            )
        elif fault == "read":
            expected.update(frames_received=0, resolution=None, failure_stage="camera_read")
        elif fault == "cancel":
            expected.update(frames_received=1, failure_stage="cancelled")
        elif fault == "fallback":
            expected.update(backend="DSHOW", backends_attempted=["MSMF", "DSHOW"])
        assert report == expected
    assert events[:2] == [("verified", DeviceAccess.WEBCAM), ("open", 0, 1400)]
    assert events[-1] == "release"


@pytest.mark.parametrize(
    "damage",
    [
        "extra",
        "face",
        "duplicate",
        "bad_resolution",
        "boolean_count",
        "list_stage",
        "dict_stage",
        "bool_stage",
        "future_stage",
    ],
)
def test_parent_rejects_images_features_duplicates_and_untyped_device_reports(damage):
    report = device_report()
    if damage == "extra":
        report["camera_image"] = "not allowed"
    elif damage == "face":
        report["mediapipe_inference_requested"] = True
    elif damage == "bad_resolution":
        report["resolution"] = [0, 720]
    elif damage == "boolean_count":
        report["frames_received"] = True
    elif damage.endswith("_stage"):
        report["failure_stage"] = {
            "list_stage": [],
            "dict_stage": {},
            "bool_stage": True,
            "future_stage": "future",
        }[damage]
    wire = json.dumps(report).encode()
    if damage == "duplicate":
        wire = wire.replace(
            b'"camera_opened": true', b'"camera_opened": false, "camera_opened": true'
        )
    with pytest.raises(ValueError):
        script().decode_device_report(wire)


@pytest.mark.parametrize(
    "fault", [None, "timeout", "unverified", "cleanup", "invalid_report", "blocked_reader"]
)
def test_parent_hard_deadline_and_confirmed_stop_precede_profile_removal(monkeypatch, fault):
    check = script()
    events = []
    release_pipe = threading.Event()
    if fault == "blocked_reader":
        clock = iter([0, 0, 0, 10.1, 12])
        monkeypatch.setattr(check.time, "monotonic", lambda: next(clock))

    class Workspace:
        directory = None

        def __init__(self, package, work, *, device):
            assert device is DeviceAccess.WEBCAM
            self.report = {"profile_created": True}
            self.retained = False

        @contextmanager
        def prepared(self):
            try:
                yield SimpleNamespace(
                    runtime=Path("unused"),
                    temporary=Path("unused"),
                    policy=SimpleNamespace(sid="unused"),
                    command=lambda camera, model: ["camera.exe"],
                )
            finally:
                if not self.retained:
                    events.append("profile_removed")
                    self.report.update(
                        profile_removed=True,
                        test_acl_removed=True,
                        cleanup_observation={"status": "no_residue_observed"},
                    )

        def retain_for_review(self):
            self.retained = True
            events.append("retain")

    class Process:
        def __init__(self, command, environment, *, isolation):
            self.isolation_verified = fault != "unverified"
            self.closed = False
            self.stdin = io.BytesIO()
            self.stdout = io.BytesIO(
                b"garbage" if fault == "invalid_report" else json.dumps(device_report()).encode()
            )
            if fault == "blocked_reader":
                self.stdout = SimpleNamespace(
                    closed=False,
                    readline=lambda size: (
                        release_pipe.wait(2) and json.dumps(device_report()).encode()
                    ),
                    read=lambda size: b"",
                )
                self.stdout.close = lambda: setattr(self.stdout, "closed", True)

        def wait(self, timeout):
            assert 0 < timeout <= 10
            if fault == "timeout":
                raise subprocess.TimeoutExpired("camera.exe", timeout)
            return 0

        def terminate(self):
            events.append("terminate")

        def close(self):
            events.append("close")
            if fault == "cleanup":
                raise OSError("unconfirmed_stop")
            self.closed = True
            release_pipe.set()
            self.stdin.close()
            self.stdout.close()

    monkeypatch.setattr(check, "IsolationWorkspace", Workspace)
    monkeypatch.setattr(check, "WindowsCameraProcess", Process)
    report = check.check(Path("unused"), Path("unused"), 0)
    assert report["passed"] is (fault is None)
    assert not report["network_privacy_verified"] and not report["real_input_sent"]
    if fault == "cleanup":
        assert events == ["terminate", "close", "retain"] and not report["worker_stopped"]
        assert report["failure_stage"] == "device_cleanup"
    else:
        assert events == ([] if fault == "unverified" else ["terminate"]) + [
            "close",
            "profile_removed",
        ]
        assert report["worker_stopped"] and report["pipes_closed"]
    if fault in {"timeout", "blocked_reader"}:
        assert report["camera_opened"] is None
        assert report["reader_stopped"] is True


def test_desktop_capture_returns_only_counts_and_releases_without_importing_mediapipe(monkeypatch):
    stop = threading.Event()
    events = []
    original_import = builtins.__import__

    def guarded(name, *args, **kwargs):
        if name == "mediapipe":
            pytest.fail("Desktop baseline must not import MediaPipe")
        return original_import(name, *args, **kwargs)

    def read():
        stop.set()
        return True, SimpleNamespace(shape=(720, 1280, 3))

    capture = SimpleNamespace(
        isOpened=lambda: True,
        set=lambda *_: None,
        read=read,
        release=lambda: events.append("released"),
    )
    monkeypatch.setattr(builtins, "__import__", guarded)
    monkeypatch.setitem(
        sys.modules,
        "cv2",
        SimpleNamespace(
            CAP_MSMF=1400,
            CAP_DSHOW=700,
            CAP_PROP_FRAME_WIDTH=3,
            CAP_PROP_FRAME_HEIGHT=4,
            CAP_PROP_FPS=5,
            VideoCapture=lambda *_: capture,
        ),
    )
    actual = camera_device_check.inspect_desktop_device(0, stop)
    expected = device_report() | {
        "check_kind": "desktop-camera-device",
        "appcontainer_token_verified": False,
        "frames_received": 1,
        "failure_stage": "cancelled",
    }
    assert actual == expected and events == ["released"]


def test_desktop_report_cannot_be_used_as_evidence_of_isolation():
    report = device_report() | {
        "check_kind": "desktop-camera-device",
        "appcontainer_token_verified": False,
    }
    probe = script()
    wire = json.dumps(report).encode()
    assert probe.decode_device_report(wire, desktop_baseline=True) == report
    with pytest.raises(ValueError):
        probe.decode_device_report(wire)
    with pytest.raises(ValueError):
        probe.decode_device_report(json.dumps(device_report()).encode(), desktop_baseline=True)


@pytest.mark.parametrize("fault", [None, "timeout", "wrong_context", "cleanup", "launch_delay"])
def test_desktop_parent_owns_five_second_limit_and_reports_cleanup(monkeypatch, fault):
    probe = script()
    events = []
    device = device_report() | {
        "check_kind": "desktop-camera-device",
        "appcontainer_token_verified": False,
    }
    if fault == "wrong_context":
        device = device_report()
    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr(probe.time, "monotonic", lambda: clock.now)

    class Process:
        def __init__(self, command, environment):
            assert command[2:5] == ["--desktop-child", "--allow-camera-check", "--camera"]
            self.closed = False
            self.stdin = io.BytesIO()
            self.stdout = io.BytesIO(json.dumps(device).encode())
            if fault == "launch_delay":
                clock.now = 5.1

        def wait(self, timeout):
            assert 0 < timeout <= 5
            if fault == "timeout":
                raise subprocess.TimeoutExpired("synthetic-child", timeout)
            return 0

        def terminate(self):
            events.append("terminate")

        def close(self):
            events.append("close")
            if fault == "cleanup":
                raise OSError("synthetic cleanup failure")
            self.closed = True
            self.stdin.close()
            self.stdout.close()

    monkeypatch.setattr(probe, "WindowsCameraProcess", Process)
    report = probe.check_desktop(0)
    assert report["passed"] is (fault is None)
    assert report["camera_capture_authorized"] is report["network_privacy_verified"] is False
    assert events[-1] == "close"
    if fault in {"timeout", "launch_delay"}:
        assert report["failure_stage"] == "device_timeout" and report["camera_opened"] is None
    elif fault == "cleanup":
        assert report["failure_stage"] == "device_cleanup" and report["cleanup_owner_retained"]
        assert len(probe._retained_desktop_probes) == 1
    if fault != "cleanup":
        assert report["worker_stopped"] and report["pipes_closed"] and report["reader_stopped"]


def test_desktop_cli_does_not_launch_without_explicit_camera_check(monkeypatch, tmp_path):
    probe = script()
    monkeypatch.setattr(
        sys,
        "argv",
        ["check_camera_device", "--desktop-baseline", "--report", str(tmp_path / "report.json")],
    )
    monkeypatch.setattr(probe, "check_desktop", lambda *_: pytest.fail("Must not open camera"))
    with pytest.raises(SystemExit) as caught:
        probe.main()
    assert caught.value.code == 2
