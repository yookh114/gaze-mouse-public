import hashlib
import importlib.util
import json
import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from gaze_mouse.windows_isolation import IsolationError


def load_script(name):
    path = Path(__file__).resolve().parents[1] / "scripts" / name
    spec = importlib.util.spec_from_file_location("probe_test_module", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_probe_model_path_in_frozen_bundle(monkeypatch, tmp_path):
    module = load_script("verify_tracking_runtime.py")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert module.model_path() == tmp_path / "models/face_landmarker.task"


def test_probe_source_model_path():
    module = load_script("verify_tracking_runtime.py")
    assert (
        module.model_path() == Path(__file__).resolve().parents[1] / "models/face_landmarker.task"
    )


def test_probe_build_has_distinct_executable_and_no_jev_or_ui(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    module = load_script("build-camera-probe.py")
    args = module.build_arguments(tmp_path)
    assert args[args.index("--name") + 1] == "GazeMouse-CameraProbe"
    assert args[args.index("--distpath") + 1] == str(tmp_path / "dist/network-probe")
    assert args[-1] == str(tmp_path / "scripts/verify_tracking_runtime.py")
    excluded = [args[i + 1] for i, value in enumerate(args[:-1]) if value == "--exclude-module"]
    assert excluded == ["PySide6", "httpx", "keyring"]


def test_runtime_without_profile_refuses_before_any_native_import(monkeypatch, tmp_path):
    module = load_script("verify_tracking_runtime.py")
    monkeypatch.setattr(sys, "argv", ["probe", "--report", str(tmp_path / "new.json")])
    monkeypatch.setattr(module, "version", lambda _: pytest.fail("No MediaPipe access"))
    with pytest.raises(SystemExit) as error:
        module.main()
    assert error.value.code == 2
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("sid", ["invalid", "S-1-15-2-123"])
def test_runtime_rejected_identity_never_imports_mediapipe(monkeypatch, tmp_path, sid):
    module = load_script("verify_tracking_runtime.py")
    monkeypatch.setattr(
        sys, "argv", ["probe", "--profile-sid", sid, "--report", str(tmp_path / "new.json")]
    )
    monkeypatch.setattr(module, "version", lambda _: pytest.fail("No MediaPipe access"))

    def reject(self):
        raise IsolationError("unexpected_isolation_token")

    monkeypatch.setattr(module.AppContainerPolicy, "verify_current_process", reject)
    with pytest.raises(SystemExit if sid == "invalid" else IsolationError):
        module.main()
    assert list(tmp_path.iterdir()) == []


def test_runtime_preserves_existing_report_before_isolation_or_inference(monkeypatch, tmp_path):
    module = load_script("verify_tracking_runtime.py")
    report = tmp_path / "saved.json"
    report.write_bytes(b"original evidence")
    monkeypatch.setattr(
        sys, "argv", ["probe", "--profile-sid", "S-1-15-2-123", "--report", str(report)]
    )
    monkeypatch.setattr(
        module.AppContainerPolicy,
        "verify_current_process",
        lambda self: pytest.fail("No native work for an occupied report"),
    )
    with pytest.raises(SystemExit) as error:
        module.main()
    assert error.value.code == 2
    assert report.read_bytes() == b"original evidence"


@pytest.mark.parametrize(
    "native, diagnostic",
    [(False, "synthetic"), (True, "synthetic"), (True, "loopback"), (True, "camera")],
)
def test_runtime_records_verified_isolation_without_claiming_network_privacy(
    monkeypatch, tmp_path, native, diagnostic
):
    module = load_script("verify_tracking_runtime.py")
    report = tmp_path / "new.json"
    monkeypatch.setattr(
        sys,
        "argv",
        ["probe", "--profile-sid", "S-1-15-2-123", "--report", str(report)]
        + (
            ["--expected-native-sha256", hashlib.sha256(b"synthetic native").hexdigest()]
            if native
            else []
        )
        + (
            ["--isolation-device", "webcam", "--loopback-ports", "51001", "51002", "51003", "51004"]
            if diagnostic != "synthetic"
            else []
        )
        + (["--camera-check", "0"] if diagnostic == "camera" else []),
    )
    verified = []
    monkeypatch.setattr(
        module.AppContainerPolicy, "verify_current_process", lambda self: verified.append(self.sid)
    )
    monkeypatch.setattr(module, "version", lambda _: "0.10.35")
    checks = []
    denial = [
        {
            "family": family,
            "transport": transport,
            "result": "access_denied",
            "native_status": 10013,
        }
        for family, transport in [(4, "tcp"), (6, "tcp"), (4, "udp"), (6, "udp")]
    ]
    if diagnostic != "synthetic":

        def probe(ports):
            assert ports == [51001, 51002, 51003, 51004]
            checks.append("denied")
            return denial

        monkeypatch.setitem(
            sys.modules,
            "loopback_probe",
            SimpleNamespace(probe=probe, denied=lambda value: value == denial),
        )
    if diagnostic == "camera":
        clock = [100.0]

        def now():
            clock[0] += 0.1
            return clock[0]

        def sleep(seconds):
            clock[0] += seconds

        monkeypatch.setattr(module, "time", SimpleNamespace(monotonic=now, sleep=sleep))
    native_checks = []
    if native:
        library = tmp_path / "libmediapipe.dll"
        library.write_bytes(b"synthetic native")
        monkeypatch.setattr(module, "native_library_path", lambda: library)
        monkeypatch.setitem(
            sys.modules,
            "mediapipe.tasks.python.core",
            SimpleNamespace(
                mediapipe_c_bindings=SimpleNamespace(
                    load_raw_library=lambda: SimpleNamespace(_handle=123)
                )
            ),
        )
        monkeypatch.setattr(
            module,
            "check_loaded_native",
            lambda *args: native_checks.append(args),
        )

    @contextmanager
    def detector(options):
        assert verified == ["S-1-15-2-123"]
        assert bool(native_checks) == native
        yield SimpleNamespace(
            detect_async=lambda image, stamp: options.result_callback(None, image, stamp)
        )

    mp = SimpleNamespace(
        tasks=SimpleNamespace(
            BaseOptions=lambda **kwargs: None,
            vision=SimpleNamespace(
                FaceLandmarkerOptions=lambda **kwargs: SimpleNamespace(**kwargs),
                RunningMode=SimpleNamespace(LIVE_STREAM=1),
                FaceLandmarker=SimpleNamespace(create_from_options=detector),
            ),
        ),
        Image=lambda **kwargs: SimpleNamespace(width=1280, height=720),
        ImageFormat=SimpleNamespace(SRGB=1),
    )
    monkeypatch.setitem(sys.modules, "mediapipe", mp)
    monkeypatch.setitem(
        sys.modules, "numpy", SimpleNamespace(zeros=lambda *args, **kw: None, uint8=1)
    )
    import gaze_mouse.tracking

    monkeypatch.setattr(
        gaze_mouse.tracking,
        "extract_observation",
        lambda result, width, height, stamp: SimpleNamespace(
            timestamp=stamp, confidence=0, features=()
        ),
    )
    released = []
    if diagnostic == "camera":
        monkeypatch.setattr(gaze_mouse.tracking, "_usable_frame", lambda frame: True)
        capture = SimpleNamespace(
            isOpened=lambda: True,
            set=lambda *a: None,
            read=lambda: (True, SimpleNamespace(shape=(720, 1280, 3))),
            release=lambda: released.append(True),
        )

        def open_camera(index, backend):
            assert index == 0 and backend == 1 and checks == ["denied", "denied"]
            return capture

        monkeypatch.setitem(
            sys.modules,
            "cv2",
            SimpleNamespace(
                VideoCapture=open_camera,
                CAP_MSMF=1,
                CAP_PROP_FRAME_WIDTH=2,
                CAP_PROP_FRAME_HEIGHT=3,
                CAP_PROP_FPS=4,
                CAP_PROP_BUFFERSIZE=5,
                COLOR_BGR2RGB=6,
                cvtColor=lambda *a: None,
            ),
        )
    module.main()
    saved = json.loads(report.read_text(encoding="utf-8"))
    expected = {
        "mediapipe_version": "0.10.35",
        "frames_submitted": 30,
        "frames_received": 30,
        "timestamps_match": True,
        "all_blank_frames_rejected": True,
        "camera_opened": diagnostic == "camera",
        "real_input_sent": False,
        "appcontainer_token_verified": True,
        "network_privacy_verified": False,
        **(
            {
                "native_library_sha256": hashlib.sha256(b"synthetic native").hexdigest(),
                "loaded_native_verified": True,
            }
            if native
            else {}
        ),
    }
    if diagnostic != "synthetic":
        assert checks == ["denied"] * 3
        expected.update(
            loopback_access_denial_verified=True,
            loopback_checks={
                phase: denial for phase in ("before_native", "native_active", "after_native")
            },
        )
    if diagnostic == "camera":
        metrics = saved["camera_metrics"]
        assert released == [True]
        assert (
            0 < metrics["callbacks"] == metrics["frames_read"] == metrics["frames_submitted"] <= 300
        )
        assert metrics["tracked_callbacks"] == 0 and metrics["resolution"] == [1280, 720]
        assert metrics["callback_fps"] > 0 and metrics["callback_latency_median_ms"] >= 0
        expected.update(camera_metrics=metrics, real_face_tracking_observed=False)
    assert saved == expected


@pytest.mark.parametrize(
    "flags",
    [
        ["--camera-check", "0"],
        ["--isolation-device", "webcam"],
        ["--loopback-ports", "1", "2", "3", "4"],
        [
            "--isolation-device",
            "webcam",
            "--expected-native-sha256",
            "a" * 64,
            "--loopback-ports",
            "1",
            "2",
            "3",
            "0",
        ],
    ],
)
def test_extended_checks_require_all_opt_ins_before_native_work(monkeypatch, tmp_path, flags):
    module = load_script("verify_tracking_runtime.py")
    monkeypatch.setattr(
        sys,
        "argv",
        ["probe", "--profile-sid", "S-1-15-2-123", "--report", str(tmp_path / "new.json"), *flags],
    )
    monkeypatch.setattr(
        module.AppContainerPolicy, "verify_current_process", lambda _: pytest.fail("No native work")
    )
    with pytest.raises(SystemExit) as error:
        module.main()
    assert error.value.code == 2 and not (tmp_path / "new.json").exists()


def test_candidate_hash_mismatch_refuses_before_mediapipe_import(monkeypatch, tmp_path):
    module = load_script("verify_tracking_runtime.py")
    library = tmp_path / "libmediapipe.dll"
    library.write_bytes(b"not the approved candidate")
    monkeypatch.setattr(module, "native_library_path", lambda: library)
    monkeypatch.setattr(module.AppContainerPolicy, "verify_current_process", lambda self: None)
    monkeypatch.setattr(module, "version", lambda _: "0.10.35")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "probe",
            "--profile-sid",
            "S-1-15-2-123",
            "--report",
            str(tmp_path / "report.json"),
            "--expected-native-sha256",
            "a" * 64,
        ],
    )
    with pytest.raises(RuntimeError, match="native_runtime_hash_mismatch"):
        module.main()
    assert not (tmp_path / "report.json").exists()


@pytest.mark.parametrize("wrong_path", [False, True])
def test_loaded_module_path_is_queried_without_loading_another_dll(
    monkeypatch, tmp_path, wrong_path
):
    module = load_script("verify_tracking_runtime.py")
    library = tmp_path / "libmediapipe.dll"
    other = tmp_path / "another.dll"
    library.write_bytes(b"candidate")
    other.write_bytes(b"candidate")

    def query(handle, output, capacity):
        assert handle == 123 and capacity == 32768
        output.value = str(other if wrong_path else library)
        return len(output.value)

    class Query:
        def __call__(self, *args):
            return query(*args)

    monkeypatch.setattr(
        module.ctypes, "WinDLL", lambda *a, **k: SimpleNamespace(GetModuleFileNameW=Query())
    )
    expected = hashlib.sha256(b"candidate").hexdigest()
    if wrong_path:
        with pytest.raises(RuntimeError, match="loaded_native_path_mismatch"):
            module.check_loaded_native(123, library, expected)
    else:
        module.check_loaded_native(123, library, expected)


def test_new_probe_build_owns_fresh_output_without_touching_previous_probes(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    module = load_script("build-camera-probe.py")
    monkeypatch.setattr(module, "__file__", str(tmp_path / "scripts/build-camera-probe.py"))
    (tmp_path / "models").mkdir()
    (tmp_path / "models/face_landmarker.task").write_bytes(b"synthetic model")
    old = tmp_path / "dist/network-probe/GazeMouse-CameraProbe/saved.exe"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"previous evidence")
    calls = []
    monkeypatch.setitem(sys.modules, "PyInstaller.__main__", SimpleNamespace(run=calls.append))
    monkeypatch.setenv("SystemRoot", str(tmp_path / "Windows"))
    monkeypatch.setenv("PATH", "synthetic-parent-path")
    monkeypatch.setenv("PYINSTALLER_CONFIG_DIR", "synthetic-parent-cache")
    monkeypatch.chdir(tmp_path)
    package = tmp_path / "dist/new/GazeMouse-CameraProbe"
    module.main(package_directory=package)
    assert len(calls) == 1
    arguments = calls[0]
    assert arguments[arguments.index("--distpath") + 1] == str(package.parent)
    assert arguments[arguments.index("--workpath") + 1].startswith(str(tmp_path / "work"))
    with pytest.raises(FileExistsError):
        module.main(package_directory=package)
    assert old.read_bytes() == b"previous evidence" and len(calls) == 1
