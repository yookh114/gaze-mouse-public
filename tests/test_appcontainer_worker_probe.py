import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from gaze_mouse.camera_protocol import encode_message
from gaze_mouse.core import FrameObservation


def load_probe():
    spec = importlib.util.spec_from_file_location(
        "worker_probe", Path(__file__).resolve().parents[1] / "scripts/appcontainer_worker_probe.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def packet(timestamp, confidence=0):
    return encode_message(
        "observation", FrameObservation(timestamp, confidence, (0.1,) * 8 if confidence else ())
    )


@pytest.mark.parametrize("fragmented", [False, True])
def test_three_blank_observations_acknowledge_only_after_complete_validation(fragmented):
    wire = b"".join(packet(value) for value in (1, 2, 3))
    chunks = iter([None, wire[:20], wire[20:]] if fragmented else [wire])
    events = []
    report = load_probe().collect_blank_observations(
        lambda: next(chunks), lambda: events.append("eof"), wait=lambda seconds: None
    )
    assert report == {"worker_observations_received": 3, "worker_timestamps_increasing": True}
    assert events == ["eof"]


@pytest.mark.parametrize(
    "wire",
    [
        b"",
        b"not json\n",
        b"x" * 4097,
        encode_message("error", "camera_failed"),
        packet(1, confidence=1),
        packet(2) + packet(1),
        b"".join(packet(value) for value in (1, 2, 3, 4)),
        b"".join(packet(value) for value in (1, 2, 3)) + b"partial",
    ],
)
def test_invalid_worker_stream_never_acknowledged_as_success(wire):
    with pytest.raises(RuntimeError, match="worker_ipc"):
        load_probe().collect_blank_observations(
            lambda: wire, lambda: pytest.fail("Must not acknowledge invalid observations")
        )


def test_silent_worker_has_bounded_deadline():
    ticks = iter((10, 11, 30))
    with pytest.raises(RuntimeError, match="timeout"):
        load_probe().collect_blank_observations(
            lambda: None,
            lambda: pytest.fail("No success on timeout"),
            clock=lambda: next(ticks),
            wait=lambda seconds: None,
        )


@pytest.mark.parametrize("evidence", [{}, {"public_ipv4_access_denied": True}])
def test_worker_requires_complete_preflight_before_native_or_file_access(evidence, tmp_path):
    with pytest.raises(RuntimeError, match="requires_prior"):
        load_probe().synthetic_worker_check(None, None, tmp_path, evidence, None)


def test_conflicting_synthetic_flags_do_not_create_a_trial(monkeypatch):
    from test_appcontainer_probe import load_probe as load_launcher

    module = load_launcher()
    monkeypatch.setattr(
        module.sys,
        "argv",
        [
            "probe",
            "--allow-temporary-profile",
            "--public-tcp-check",
            "--synthetic-runtime-check",
            "--synthetic-worker-check",
        ],
    )
    monkeypatch.setattr(module.tempfile, "mkdtemp", lambda **kwargs: pytest.fail("No mutation"))
    with pytest.raises(SystemExit) as error:
        module.main()
    assert error.value.code == 2


@pytest.mark.parametrize("failure", [None, "exit", "trailing"])
def test_early_eof_requires_clean_exit_without_observations(monkeypatch, tmp_path, failure):
    module = load_probe()
    monkeypatch.setitem(sys.modules, "msvcrt", SimpleNamespace(get_osfhandle=lambda fd: fd))

    def peek(handle, buffer, size, read, available, left):
        available._obj.value = 1 if failure == "trailing" else 0
        return True

    def run(executable, arguments, sid, **kwargs):
        assert "--synthetic" in arguments
        assert arguments[arguments.index("--profile-sid") + 1] == "S-1-15-2-123"
        assert arguments[arguments.index("--isolation-device") + 1] == "none"
        assert kwargs["timeout_ms"] == 20000
        assert len(set(kwargs["stdio"])) == 3
        if failure == "trailing":
            import os

            os.write(kwargs["stdio"][1], b"x")
        kwargs["on_started"]()
        return 1 if failure == "exit" else 0

    from test_appcontainer_probe import load_probe as load_launcher

    launcher = load_launcher()
    api = object.__new__(launcher.WindowsContainer)
    api.kernel = SimpleNamespace(PeekNamedPipe=peek)
    monkeypatch.setattr(
        launcher.WindowsContainer, "run", lambda self, *args, **kwargs: run(*args, **kwargs)
    )
    monkeypatch.setattr(launcher.WindowsContainer, "sid_text", lambda self, sid: "S-1-15-2-123")
    report = {"public_ipv4_access_denied": True, "isolation_token_checked": True}
    if failure:
        with pytest.raises(RuntimeError, match="worker"):
            module.synthetic_worker_check(
                api,
                None,
                tmp_path,
                report,
                lambda *args: (tmp_path, {}),
                mode=module.WorkerCheckMode.EARLY_EOF,
            )
        assert report.get("worker_early_eof_passed") is not True
    else:
        module.synthetic_worker_check(
            api,
            None,
            tmp_path,
            report,
            lambda *args: (tmp_path, {}),
            mode=module.WorkerCheckMode.EARLY_EOF,
        )
        assert report["worker_early_eof_passed"] is True
    assert report["worker_eof_sent"] is True
    assert report["mediapipe_started"] is None
    assert "worker_ipc_passed" not in report
    assert "worker_observations_received" not in report


def test_unknown_worker_mode_is_rejected_before_native_access(tmp_path):
    with pytest.raises(ValueError, match="invalid_worker_check_mode"):
        load_probe().synthetic_worker_check(None, None, tmp_path, {}, None, mode="unknown")


def test_early_eof_cli_requires_worker_before_creating_files(monkeypatch):
    from test_appcontainer_probe import load_probe as load_launcher

    module = load_launcher()
    monkeypatch.setattr(
        module.sys,
        "argv",
        ["probe", "--allow-temporary-profile", "--worker-check-mode", "early-eof"],
    )
    monkeypatch.setattr(module.tempfile, "mkdtemp", lambda **kwargs: pytest.fail("No mutation"))
    with pytest.raises(SystemExit) as error:
        module.main()
    assert error.value.code == 2


def test_startup_timings_keep_only_bounded_allowlisted_numeric_stages():
    log = (
        b"GAZE_STARTUP python_entry 10.500000\n"
        b"GAZE_STARTUP imports_ready 11.250000\n"
        b"GAZE_STARTUP unknown_private_field 12.000000\n"
        b"GAZE_STARTUP detector_ready 9.000000\n"
        b"GAZE_STARTUP worker_exit 71.000000\n"
        b"GAZE_STARTUP main_ready nan\n"
        b"arbitrary diagnostics\xff\n"
    )
    assert load_probe().startup_timings(log, 10) == {"python_entry": 500, "imports_ready": 1250}
