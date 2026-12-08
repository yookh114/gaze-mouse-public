import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from gaze_mouse.windows_image_match import ImageExpectation


def module():
    path = Path(__file__).resolve().parents[1] / "scripts/check_local_pipe.py"
    spec = importlib.util.spec_from_file_location("check_local_pipe", path)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


@pytest.mark.parametrize("fail_on", [None, False, True])
@pytest.mark.parametrize("failure", ["os", "timeout"])
def test_report_distinguishes_transport_from_source_lifetime_and_privacy(
    monkeypatch, fail_on, failure
):
    check = module()
    calls = []

    def exchange(*, reject_peer, image_reference=None):
        calls.append(reject_peer)
        if reject_peer is fail_on:
            if failure == "timeout":
                raise subprocess.TimeoutExpired(["private endpoint and payload"], 3)
            raise OSError("private account endpoint and payload")

    monkeypatch.setattr(check, "_exchange", exchange)
    report = check.check()
    assert calls == ([False] if fail_on is False else [False, True])
    assert report["passed"] is (fail_on is None)
    assert report["message_exchange_verified"] is (fail_on is not False)
    assert report["peer_token_policy_verified"] is (fail_on is not False)
    assert not report["peer_image_reference_match_verified"]
    assert report["unexpected_peer_rejected"] is (fail_on is None)
    assert report["cleanup_verified"] is (fail_on is None)
    assert not any(
        report[key]
        for key in (
            "windows_settings_written",
            "wfp_engine_opened",
            "camera_opened",
            "mediapipe_inference_requested",
            "network_probe_requested",
            "real_input_sent",
            "firewall_changed",
            "job_policy_changed",
            "source_authentication_verified",
            "independent_lifetime_verified",
            "network_privacy_verified",
            "recovery_ready",
        )
    )
    assert "private" not in json.dumps(report)


@pytest.mark.parametrize("approve", [False, True])
def test_cli_needs_explicit_scope_and_never_replaces_existing_evidence(
    monkeypatch, tmp_path, approve
):
    check = module()
    path = tmp_path / "evidence.json"
    path.write_text("existing", encoding="utf-8")
    monkeypatch.setattr(check, "check", lambda: pytest.fail("No probe"))
    monkeypatch.setattr(
        sys,
        "argv",
        ["check_local_pipe.py", "--report", str(path)] + (["--local-ipc-check"] if approve else []),
    )
    with pytest.raises(SystemExit) as result:
        check.main()
    assert result.value.code == 2 and path.read_text() == "existing"


@pytest.mark.parametrize("fails", [False, True])
def test_image_reference_reports_match_only_not_publisher_or_source_authentication(
    monkeypatch, fails
):
    check = module()
    expectation = ImageExpectation(r"C:\fixed\python.exe", "a" * 64)
    calls = []

    def exchange(*, reject_peer, image_reference):
        calls.append((reject_peer, image_reference))
        if fails:
            raise OSError("private image path and digest")

    monkeypatch.setattr(check, "_exchange", exchange)
    report = check.check(image_reference=expectation)
    assert calls == (
        [(False, expectation)] if fails else [(False, expectation), (True, expectation)]
    )
    assert report["peer_image_reference_match_verified"] is (not fails)
    assert not report["source_authentication_verified"] and not report["recovery_ready"]
    assert "fixed" not in json.dumps(report) and "private" not in json.dumps(report)
    assert "a" * 64 not in json.dumps(report)


@pytest.mark.parametrize(
    "arguments",
    [
        ["--image-reference", r"C:\fixed\python.exe"],
        ["--expected-image-sha256", "a" * 64],
        ["--image-reference", r"\\server\file.exe", "--expected-image-sha256", "a" * 64],
        ["--image-reference", r"C:\fixed\python.exe", "--expected-image-sha256", "bad"],
    ],
)
def test_incomplete_or_invalid_image_cli_reference_never_starts_probe(
    monkeypatch, tmp_path, arguments
):
    check = module()
    report = tmp_path / "new.json"
    monkeypatch.setattr(check, "check", lambda **kwargs: pytest.fail("No probe"))
    monkeypatch.setattr(
        sys, "argv", ["probe", "--local-ipc-check", "--report", str(report), *arguments]
    )
    with pytest.raises(SystemExit) as result:
        check.main()
    assert result.value.code == 2 and not report.exists()


def test_reference_for_different_runtime_is_rejected_before_files_or_child(monkeypatch):
    check = module()
    monkeypatch.setattr(check, "_probe_command", lambda endpoint: [r"C:\fixed\python.exe"])
    monkeypatch.setattr(check, "ImageFileMatch", lambda value: pytest.fail("No file open"))
    monkeypatch.setattr(check.subprocess, "Popen", lambda *a, **kw: pytest.fail("No process"))
    with pytest.raises(check.LocalPipeError, match="reference_mismatch"):
        check._exchange(
            reject_peer=False, image_reference=ImageExpectation(r"C:\other\python.exe", "a" * 64)
        )


@pytest.mark.parametrize("fault", [None, "read", "wait"])
def test_image_reference_outlives_owned_child_even_when_probe_fails(monkeypatch, fault):
    check = module()
    reference = ImageExpectation(r"C:\fixed\python.exe", "a" * 64)
    events = []

    class Image:
        def __enter__(self):
            events.append("image_open")
            return self

        def __exit__(self, *args):
            assert child.done
            events.append("image_close")

        def verify(self, process, pid):
            events.append("image_verify")

    class Server:
        def __init__(self):
            self.values = iter([b'{"probe":1}', b'{"probe":3}'])

        def __enter__(self):
            return self

        def __exit__(self, *args):
            events.append("server_close")

        def accept(self, expected, **kwargs):
            events.append("accept")

        def read(self, **kwargs):
            if fault == "read":
                raise OSError("synthetic_read_failure")
            return next(self.values)

        def write(self, *args, **kwargs):
            pass

    class Pin:
        pid = 10

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

    class Handle(int):
        def Close(self):
            events.append("process_handle_close")

    class Child:
        _handle = Handle(17)
        done = False
        waited = False

        def poll(self):
            return 0 if self.done else None

        def terminate(self):
            events.append("terminate_numeric_child")

        def wait(self, **kwargs):
            if fault == "wait" and not self.waited:
                self.waited = True
                raise subprocess.TimeoutExpired("owned_numeric_fixture", 3)
            self.done = True
            events.append("child_exit")
            return 0

    child = Child()
    monkeypatch.setattr(check, "_probe_command", lambda endpoint: [reference.path])
    monkeypatch.setattr(check, "ImageFileMatch", lambda value: Image())
    monkeypatch.setattr(check, "LocalPipe", SimpleNamespace(listen=lambda endpoint: Server()))
    monkeypatch.setattr(check, "TokenPinnedProcess", lambda handle: Pin())
    monkeypatch.setattr(check.subprocess, "Popen", lambda *args, **kwargs: child)
    if fault:
        with pytest.raises(OSError if fault == "read" else subprocess.TimeoutExpired):
            check._exchange(reject_peer=False, image_reference=reference)
    else:
        check._exchange(reject_peer=False, image_reference=reference)
    assert events[:4] == ["image_open", "image_verify", "accept", "image_verify"]
    assert events[-3:] == ["child_exit", "process_handle_close", "image_close"]
    assert events.index("server_close") < events.index("child_exit")
    assert ("terminate_numeric_child" in events) is (fault is not None)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows local image and owned peer")
def test_native_cross_process_image_reference_match_does_not_authorize_recovery():
    check = module()
    reference = Path(sys.base_prefix) / "python.exe"
    with reference.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    report = check.check(image_reference=ImageExpectation(str(reference), digest))
    assert report["passed"] and report["cleanup_verified"]
    assert report["peer_image_reference_match_verified"] and report["peer_token_policy_verified"]
    assert not report["source_authentication_verified"] and not report["recovery_ready"]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows owned local IPC processes")
def test_native_cross_process_messages_and_wrong_peer_rejection_without_restoration():
    report = module().check()
    assert report["passed"] and report["cleanup_verified"]
    assert report["message_exchange_verified"] and report["unexpected_peer_rejected"]
    assert report["peer_token_policy_verified"]
    assert not report["source_authentication_verified"]
    assert not report["independent_lifetime_verified"]
    assert not report["recovery_ready"]
