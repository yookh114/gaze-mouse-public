import importlib.util
import json
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from gaze_mouse.windows_isolation import DeviceAccess


def script(monkeypatch):
    directory = Path(__file__).resolve().parents[1] / "scripts"
    monkeypatch.syspath_prepend(str(directory))
    spec = importlib.util.spec_from_file_location(
        "check_camera_enumeration", directory / "check_camera_enumeration.py"
    )
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


@pytest.mark.parametrize(
    "code,expected",
    [
        (1000, {"status": "success", "device_count": 0, "native_code": None}),
        (1001, {"status": "success", "device_count": 1, "native_code": None}),
        (1064, {"status": "success", "device_count": 64, "native_code": None}),
        (
            -2147024891,
            {"status": "native_error", "device_count": None, "native_code": "0x80070005"},
        ),
        (2147942405, {"status": "native_error", "device_count": None, "native_code": "0x80070005"}),
        (0, {"status": "invalid_report", "device_count": None, "native_code": "0x00000000"}),
        (1065, {"status": "invalid_report", "device_count": None, "native_code": "0x00000429"}),
    ],
)
def test_decoder_preserves_native_error_and_never_treats_zero_exit_as_device_success(
    monkeypatch, code, expected
):
    assert script(monkeypatch).decode_count(code) == expected


@pytest.mark.parametrize("code", [True, 1000.0, "1000", 2**32, -(2**31) - 1])
def test_decoder_rejects_malformed_counts(monkeypatch, code):
    with pytest.raises(ValueError, match="invalid_enumeration_code"):
        script(monkeypatch).decode_count(code)


@pytest.mark.parametrize(
    "isolated_code,fault,completed,match,failure",
    [
        (1001, None, True, True, None),
        (1000, None, True, False, None),
        (2147942405, None, True, None, None),
        (0, None, False, None, "enumerate"),
        (1001, "prepare", False, None, "preparing"),
        (1001, "compile", False, None, "compile_helper"),
        (1001, "host_timeout", False, None, "enumerate"),
        (1001, "isolated_cleanup", False, None, "enumerate"),
        (1001, "residue", False, True, "cleanup"),
    ],
)
def test_diagnostic_reports_stage_comparison_and_cleanup_without_authorizing_capture(
    monkeypatch, isolated_code, fault, completed, match, failure
):
    check = script(monkeypatch)
    calls = []

    class Workspace:
        directory = Path("new-trial")

        def __init__(self, package, work, *, device):
            assert device is DeviceAccess.WEBCAM
            self.report = {
                "profile_created": fault != "prepare",
                "profile_removed": fault != "prepare",
                "test_acl_removed": fault != "prepare",
                "cleanup_observation": {
                    "status": "residue_observed" if fault == "residue" else "no_residue_observed"
                },
            }

        @contextmanager
        def prepared(self):
            if fault == "prepare":
                raise RuntimeError("preparation_failed")
            calls.append("prepared")
            try:
                yield SimpleNamespace()
            finally:
                calls.append("workspace_cleanup")

    def run(command, **kwargs):
        if command[0].endswith("csc.exe"):
            assert kwargs["check"] and kwargs["timeout"] == 30
            if fault == "compile":
                raise subprocess.CalledProcessError(1, command)
            return SimpleNamespace(returncode=0)
        phase = command[1]
        calls.append(("host", phase))
        assert kwargs["timeout"] == 8
        assert kwargs["stdout"] == kwargs["stderr"] == subprocess.DEVNULL
        if phase == "--enumerate" and fault == "host_timeout":
            raise subprocess.TimeoutExpired(command, 8)
        return SimpleNamespace(returncode=1001 if phase == "--enumerate" else 1000)

    def isolated(helper, arguments, isolation, workspace):
        phase = arguments[0]
        calls.append(("isolated", phase))
        if phase == "--enumerate" and fault == "isolated_cleanup":
            raise RuntimeError("cleanup_unconfirmed")
        return isolated_code if phase == "--enumerate" else 1000

    monkeypatch.setattr(check, "IsolationWorkspace", Workspace)
    monkeypatch.setattr(check.subprocess, "run", run)
    monkeypatch.setattr(check, "isolated_probe", isolated)
    report = check.check(Path("unused-package"), Path("unused-work"))
    observed = {
        key: value
        for key, value in report.items()
        if key not in {"elapsed_ms", "isolation_workspace", "stages", "failure_stage"}
    }
    assert observed == {
        "check_kind": "camera-enumeration-only",
        "device_access": "webcam",
        "network_capabilities_requested": False,
        "isolated_source_check_requested": False,
        "frames_requested": False,
        "camera_opened": False,
        "frames_received": 0,
        "mediapipe_inference_requested": False,
        "network_probe_requested": False,
        "network_privacy_verified": False,
        "camera_capture_authorized": False,
        "real_input_sent": False,
        "firewall_changed": False,
        "trial": "new-trial",
        "diagnostic_completed": completed,
        "enumeration_counts_match": match,
    }
    assert report.get("failure_stage") == failure
    if fault not in {"prepare", "compile"}:
        assert calls[-1] == "workspace_cleanup"
        assert (
            report["stages"]["startup"]
            == report["stages"]["attributes"]
            == {
                "host": {"status": "success", "device_count": 0, "native_code": None},
                "isolated": {"status": "success", "device_count": 0, "native_code": None},
            }
        )
    if completed or fault == "residue" or isolated_code == 0:
        assert report["stages"]["enumerate"] == {
            "host": check.decode_count(1001),
            "isolated": check.decode_count(isolated_code),
        }


@pytest.mark.parametrize("approval,existing", [(False, False), (True, True)])
def test_cli_refuses_missing_approval_or_overwriting_evidence_before_mutations(
    monkeypatch, tmp_path, approval, existing
):
    check = script(monkeypatch)
    report = tmp_path / "report.json"
    if existing:
        report.write_text("existing evidence", encoding="utf-8")
    monkeypatch.setattr(check, "check", lambda *args: pytest.fail("No profile or subprocess"))
    argv = ["check_camera_enumeration.py", "--report", str(report)]
    if approval:
        argv.append("--allow-temporary-profile")
    monkeypatch.setattr(sys, "argv", argv)
    with pytest.raises(SystemExit) as result:
        check.main()
    assert result.value.code == 2
    if existing:
        assert report.read_text(encoding="utf-8") == "existing evidence"
    else:
        assert not report.exists()


def test_cli_completion_does_not_label_camera_or_network_as_passed(monkeypatch, tmp_path):
    check = script(monkeypatch)
    report_path = tmp_path / "report.json"
    report = {
        "diagnostic_completed": True,
        "enumeration_counts_match": False,
        "camera_opened": False,
        "network_privacy_verified": False,
        "camera_capture_authorized": False,
    }
    monkeypatch.setattr(check, "check", lambda *args, **kwargs: report)
    monkeypatch.setattr(
        sys,
        "argv",
        ["check_camera_enumeration.py", "--allow-temporary-profile", "--report", str(report_path)],
    )
    assert check.main() == 0
    assert json.loads(report_path.read_text(encoding="utf-8")) == report


@pytest.mark.parametrize(
    "code,status",
    [
        (2000, "source_created_and_shutdown"),
        (3000, "isolation_rejected"),
        (2147942405, "native_error"),
        (1001, "invalid_report"),
    ],
)
def test_source_report_does_not_confuse_enumeration_with_source_creation(monkeypatch, code, status):
    assert script(monkeypatch).decode_source(code) == {
        "status": status,
        "native_code": None if code in {2000, 3000} else f"0x{code:08x}",
    }


@pytest.mark.parametrize(
    "source_code,fault", [(2000, None), (2147942405, None), (3000, None), (2000, "timeout")]
)
def test_source_initialization_runs_only_as_bounded_isolated_probe(monkeypatch, source_code, fault):
    check = script(monkeypatch)
    calls = []

    class Workspace:
        directory = Path("new-trial")
        report = {
            "profile_created": True,
            "profile_removed": True,
            "test_acl_removed": True,
            "cleanup_observation": {"status": "no_residue_observed"},
        }

        def __init__(self, *args, **kwargs):
            assert kwargs["device"] is DeviceAccess.WEBCAM

        @contextmanager
        def prepared(self):
            yield SimpleNamespace()

    def baseline(command, **kwargs):
        assert "--activate-isolated" not in command
        return SimpleNamespace(returncode=1001 if "--enumerate" in command else 1000)

    def isolated(helper, arguments, *args, **kwargs):
        calls.append(arguments)
        if arguments == ["--activate-isolated"]:
            assert kwargs == {"timeout": 6}
            if fault:
                raise subprocess.TimeoutExpired(arguments, 6)
            return source_code
        return 1001 if arguments == ["--enumerate"] else 1000

    monkeypatch.setattr(check, "IsolationWorkspace", Workspace)
    monkeypatch.setattr(check.subprocess, "run", baseline)
    monkeypatch.setattr(check, "isolated_probe", isolated)
    report = check.check(Path("unused"), Path("unused"), source_check=True)
    assert calls == [["--startup"], ["--attributes"], ["--enumerate"], ["--activate-isolated"]]
    assert report["frames_requested"] is False
    assert report["diagnostic_completed"] is (fault is None and source_code != 3000)
    assert report["camera_capture_authorized"] is report["network_privacy_verified"] is False
    if fault or source_code == 3000:
        assert report["failure_stage"] == "isolated_source"
    else:
        assert report["isolated_source"] == check.decode_source(source_code)
