import importlib.util
import json
import sys
from pathlib import Path

import pytest

from gaze_mouse.windows_event_collection import EventCollectionError


def module():
    path = Path(__file__).resolve().parents[1] / "scripts/check_wfp_guard.py"
    spec = importlib.util.spec_from_file_location("check_wfp_guard", path)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


@pytest.mark.parametrize(
    "fault", [None, "initial_read", "handshake", "cleanup", "final_read", "changed"]
)
def test_readonly_check_never_requests_writes_and_discloses_failed_cleanup(monkeypatch, fault):
    check = module()
    events = []

    class Engine:
        reads = 0

        def __enter__(self):
            return self

        def __exit__(self, *args):
            events.append("engine_close")

        def read(self):
            self.reads += 1
            if fault == "initial_read" or self.reads == 2 and fault == "final_read":
                raise RuntimeError("read_failed")
            return 0 if self.reads == 2 and fault == "changed" else 1

        def read_keywords(self):
            return 3

    class Guard:
        def __init__(self, **kwargs):
            self.report = {"restoration_verified": False}

        def start(self, snapshot):
            assert snapshot == {
                "original_value": 1,
                "original_keywords": 3,
                "restore_collection": False,
                "restore_keywords": False,
            }
            events.append("start")
            if fault == "handshake":
                raise RuntimeError("handshake_failed")

        def ensure_active(self):
            events.append("active")

        def close(self):
            events.append("guard_close")
            if fault == "cleanup":
                raise RuntimeError("guard_cleanup_unverified")
            self.report["restoration_verified"] = True

    monkeypatch.setattr(check, "_EventEngine", Engine)
    monkeypatch.setattr(check, "RecoveryGuard", Guard)
    report = check.check()
    assert report["passed"] is (fault is None)
    assert (
        report["windows_settings_written"] is False and report["network_privacy_verified"] is False
    )
    assert events == (
        []
        if fault == "initial_read"
        else ["start"] + ([] if fault == "handshake" else ["active"]) + ["guard_close"]
    ) + ["engine_close"]


@pytest.mark.parametrize("approve", [False, True])
def test_cli_requires_approval_and_preserves_existing_report(monkeypatch, tmp_path, approve):
    check = module()
    report = tmp_path / "existing.json"
    report.write_text("existing evidence", encoding="utf-8")
    monkeypatch.setattr(check, "check", lambda: pytest.fail("No native calls"))
    monkeypatch.setattr(
        sys,
        "argv",
        ["check_wfp_guard.py", "--report", str(report)]
        + (["--read-only-native-check"] if approve else []),
    )
    with pytest.raises(SystemExit) as result:
        check.main()
    assert result.value.code == 2 and report.read_text() == "existing evidence"


@pytest.mark.parametrize(
    "error,reason,status",
    [
        (
            EventCollectionError("event_engine_open_failed", native_status=5),
            "event_engine_open_failed",
            5,
        ),
        (
            EventCollectionError("event_collection_read_failed", native_status=0x80320001),
            "event_collection_read_failed",
            0x80320001,
        ),
        (
            EventCollectionError("invalid_event_collection_value"),
            "invalid_event_collection_value",
            None,
        ),
        (
            EventCollectionError("private-path-and-user-data", native_status=5),
            "readonly_check_failed",
            5,
        ),
        (OSError(5, "private-path-and-user-data"), "readonly_check_failed", None),
        (RuntimeError("private-path-and-user-data"), "readonly_check_failed", None),
    ],
)
def test_read_failure_has_safe_reason_and_returned_status_without_private_exception_text(
    monkeypatch, error, reason, status
):
    check = module()
    events = []

    class Engine:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            events.append("closed")

        def read(self):
            raise error

    monkeypatch.setattr(check, "_EventEngine", Engine)
    monkeypatch.setattr(check, "RecoveryGuard", lambda **kwargs: pytest.fail("No child or write"))
    report = check.check()
    assert report["passed"] is False
    assert report["failure_stage"] == "read_initial_options"
    assert report["failure_reason"] == reason
    assert report.get("native_status") == status
    assert "recovery_guard" not in report
    assert not any(
        report[key]
        for key in (
            "windows_settings_written",
            "camera_opened",
            "mediapipe_inference_requested",
            "network_probe_requested",
            "real_input_sent",
            "firewall_changed",
            "network_privacy_verified",
        )
    )
    assert "private-path-and-user-data" not in json.dumps(report)
    assert events == ["closed"]
