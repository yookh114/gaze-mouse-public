import importlib.util
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from gaze_mouse.camera_session import CameraState
from gaze_mouse.windows_isolation import DeviceAccess
from gaze_mouse.windows_process import CameraLaunchCleanupError


def module():
    path = Path(__file__).resolve().parents[1] / "scripts/check_camera_isolation.py"
    spec = importlib.util.spec_from_file_location("check_camera_isolation", path)
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


@pytest.mark.parametrize(
    "baseline,isolated,status",
    [(0, 1, "denied"), (0, 0, "failed"), (0, 2, "failed"), (3, 1, "baseline_unavailable")],
)
def test_denial_requires_successful_baseline_and_explicit_access_denial(baseline, isolated, status):
    assert module().probe_result(baseline, isolated) == {
        "baseline_code": baseline,
        "isolated_code": isolated,
        "status": status,
    }


@pytest.mark.parametrize("stopped", [True, False])
def test_failed_launch_cleanup_retains_lease_only_if_still_unconfirmed(monkeypatch, stopped):
    check = module()
    events = []
    owner = SimpleNamespace(closed=stopped, close=lambda: events.append("close_transferred_owner"))

    def launch(*args, **kwargs):
        raise CameraLaunchCleanupError(owner)

    monkeypatch.setattr(check, "WindowsCameraProcess", launch)
    workspace = SimpleNamespace(retain_for_review=lambda: events.append("retain_profile"))
    prepared = SimpleNamespace(temporary=Path("unused"), policy=None)
    with pytest.raises(RuntimeError, match="socket_probe_launch_cleanup_unconfirmed"):
        check.isolated_probe(Path("unused.exe"), [], prepared, workspace)
    assert events == ["close_transferred_owner"] + ([] if stopped else ["retain_profile"])


@pytest.mark.parametrize("elapsed", [2, 7])
def test_probe_deadline_includes_launch_and_closes_before_workspace_cleanup(monkeypatch, elapsed):
    check = module()
    events = []
    times = iter([10, 10 + elapsed])
    monkeypatch.setattr(check.time, "monotonic", lambda: next(times))

    class Process:
        isolation_verified = True
        closed = True
        stdin = SimpleNamespace(close=lambda: events.append("stdin"))
        stdout = SimpleNamespace(close=lambda: events.append("stdout"))

        def __init__(self, *args, **kwargs):
            events.append("launch")

        def wait(self, *, timeout):
            events.append(("wait", timeout))
            return 2000

        def close(self):
            events.append("close")

    monkeypatch.setattr(check, "WindowsCameraProcess", Process)
    prepared = SimpleNamespace(temporary=Path("unused"), policy=None)
    if elapsed >= 6:
        with pytest.raises(subprocess.TimeoutExpired):
            check.isolated_probe(Path("unused.exe"), [], prepared, SimpleNamespace(), timeout=6)
    else:
        assert (
            check.isolated_probe(Path("unused.exe"), [], prepared, SimpleNamespace(), timeout=6)
            == 2000
        )
    assert events == ["launch"] + ([] if elapsed >= 6 else [("wait", 6 - elapsed)]) + [
        "close",
        "stdin",
        "stdout",
    ]


@pytest.mark.parametrize("timeout", [True, 0, -1, 9, float("inf"), float("nan")])
def test_invalid_probe_timeout_rejected_before_native_launch(monkeypatch, timeout):
    check = module()
    monkeypatch.setattr(
        check, "WindowsCameraProcess", lambda *args, **kwargs: pytest.fail("No launch")
    )
    with pytest.raises(ValueError, match="invalid_isolated_probe_timeout"):
        check.isolated_probe(Path("unused.exe"), [], None, None, timeout=timeout)


def test_cli_preserves_existing_report_before_any_profile_or_network(monkeypatch, tmp_path):
    check = module()
    report = tmp_path / "report.json"
    report.write_text("existing evidence", encoding="utf-8")
    monkeypatch.setattr(check, "check", lambda *args, **kwargs: pytest.fail("No mutations"))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "check_camera_isolation.py",
            "--allow-temporary-profile",
            "--public-network-check",
            "--report",
            str(report),
        ],
    )
    with pytest.raises(SystemExit) as result:
        check.main()
    assert result.value.code == 2 and report.read_text(encoding="utf-8") == "existing evidence"


def test_temporary_collection_requires_explicit_drop_check_before_any_mutation(
    monkeypatch, tmp_path
):
    check = module()
    monkeypatch.setattr(
        check, "IsolationWorkspace", lambda *args, **kwargs: pytest.fail("No profile")
    )
    with pytest.raises(ValueError, match="temporary_collection_requires_drop_check"):
        check.check(
            Path("unused"),
            tmp_path,
            device=DeviceAccess.WEBCAM,
            synthetic=False,
            temporary_collection=True,
        )
    monkeypatch.setattr(check, "check", lambda *args, **kwargs: pytest.fail("No mutations"))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "check_camera_isolation.py",
            "--allow-temporary-profile",
            "--public-network-check",
            "--temporary-event-collection",
            "--report",
            str(tmp_path / "new.json"),
        ],
    )
    with pytest.raises(SystemExit) as result:
        check.main()
    assert result.value.code == 2 and not (tmp_path / "new.json").exists()


def test_capability_drop_keyword_requires_separate_collection_flag_before_profile(
    monkeypatch, tmp_path
):
    check = module()
    monkeypatch.setattr(
        check, "IsolationWorkspace", lambda *args, **kwargs: pytest.fail("No profile")
    )
    with pytest.raises(ValueError, match="capability_drops_require_temporary_collection"):
        check.check(
            Path("unused"),
            tmp_path,
            device=DeviceAccess.WEBCAM,
            synthetic=False,
            wfp_drops=True,
            capability_drops=True,
        )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "check_camera_isolation.py",
            "--allow-temporary-profile",
            "--public-network-check",
            "--wfp-drop-check",
            "--temporary-capability-drop-events",
            "--report",
            str(tmp_path / "new.json"),
        ],
    )
    with pytest.raises(SystemExit) as result:
        check.main()
    assert result.value.code == 2 and not (tmp_path / "new.json").exists()


@pytest.mark.parametrize(
    "fault",
    [
        None,
        "network_timeout",
        "cleanup",
        "synthetic_timeout",
        "synthetic_cleanup_pending",
        "synthetic_failed",
        "udp_timeout",
        "udp_drop",
        "udp_drop_read_unavailable",
        "udp_receive_with_drop",
        "collection_success",
        "collection_restore_failed",
        "collection_enable_failed",
    ],
)
def test_check_records_partial_network_and_synthetic_cleanup_without_false_success(
    monkeypatch, fault
):
    check = module()

    class Workspace:
        directory = Path("new-trial")

        def __init__(self, *args, **kwargs):
            self.report = {
                "profile_created": True,
                "profile_removed": fault != "cleanup",
                "test_acl_removed": fault != "cleanup",
                "cleanup_observation": {"status": "no_residue_observed"},
            }

        @contextmanager
        def prepared(self):
            yield SimpleNamespace(policy=SimpleNamespace(sid="S-1-15-2-123-456-789"))

    def run(command, **kwargs):
        if fault == "network_timeout" and "--public-ipv4" in command:
            raise subprocess.TimeoutExpired(command, 6)
        return SimpleNamespace(returncode=3 if any("ipv6" in str(arg) for arg in command) else 0)

    class Socket:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def bind(self, address):
            pass

        def listen(self, backlog):
            pass

        def getsockname(self):
            return ("loopback", 1234)

    class Session:
        def __init__(self, *args, **kwargs):
            self.state = CameraState.FAILED if fault == "synthetic_failed" else CameraState.CLOSED
            self.waits = iter([False, fault != "synthetic_cleanup_pending"])

        def start(self):
            pass

        def wait(self, timeout):
            return (
                next(self.waits)
                if fault
                and fault.startswith("synthetic_timeout")
                or fault == "synthetic_cleanup_pending"
                else True
            )

        def close(self):
            pass

        def is_alive(self):
            return fault == "synthetic_cleanup_pending"

        def diagnostics(self):
            return (
                {}
                if self.is_alive()
                else {"blank_observations_received": 3, "appcontainer_token_verified": True}
            )

    monkeypatch.setattr(check, "IsolationWorkspace", Workspace)
    monkeypatch.setattr(check.subprocess, "run", run)
    monkeypatch.setattr(check.socket, "socket", lambda *args: Socket())

    def isolated(helper, args, *rest):
        if args[0] == "--udp-public-ipv4" and fault and fault.startswith(("udp_", "collection_")):
            return 0 if fault == "udp_receive_with_drop" else 2
        return 3 if any("ipv6" in arg for arg in args) else 1 if args[0].startswith("--") else 17

    drop_reads = []

    def read_drops(helper, sid, address, started, finished):
        drop_reads.append((sid, address))
        return {
            "status": "drop_observed"
            if fault in ("udp_drop", "collection_success", "collection_restore_failed")
            else "query_unavailable",
            "matching_drops": 1
            if fault in ("udp_drop", "collection_success", "collection_restore_failed")
            else 0,
        }

    collection_events = []

    class Collection:
        def __init__(self, *, capability_drops):
            assert not capability_drops
            self.report = {"restored_verified": False}

        @contextmanager
        def enabled(self, journal):
            collection_events.append("enable")
            try:
                if fault == "collection_enable_failed":
                    raise RuntimeError("enable_failed")
                yield
            finally:
                collection_events.append("restore")
                self.report["restored_verified"] = fault != "collection_restore_failed"
                if fault == "collection_restore_failed":
                    raise RuntimeError("restore_failed")

    monkeypatch.setattr(check, "TemporaryEventCollection", Collection)
    monkeypatch.setattr(check, "isolated_probe", isolated)
    monkeypatch.setattr(check, "read_udp_drops", read_drops)
    monkeypatch.setattr(check, "CameraSession", Session)
    report = check.check(
        Path("unused"),
        Path("unused"),
        device=DeviceAccess.WEBCAM,
        synthetic=True,
        wfp_drops=fault in ("udp_drop", "udp_drop_read_unavailable", "udp_receive_with_drop")
        or bool(fault and fault.startswith("collection_")),
        temporary_collection=bool(fault and fault.startswith("collection_")),
    )
    assert report["passed"] is (fault in (None, "udp_drop", "collection_success"))
    assert report["network_privacy_verified"] is False and report["camera_opened"] is False
    if fault in (
        "network_timeout",
        "udp_timeout",
        "udp_drop_read_unavailable",
        "udp_receive_with_drop",
    ):
        assert report["failure_stage"] == "network_probes"
        assert "synthetic_session" not in report
    elif fault == "cleanup":
        assert report["failure_stage"] == "network_cleanup"
    elif fault in ("collection_restore_failed", "collection_enable_failed"):
        assert report["failure_stage"] == "temporary_event_collection"
        assert "synthetic_session" not in report
    else:
        assert report["all_public_families_denied"] is False
        assert report["synthetic_session_alive"] is (fault == "synthetic_cleanup_pending")
        assert report["synthetic_cleanup_pending"] is (fault == "synthetic_cleanup_pending")
        assert report["synthetic_session"] == (
            {}
            if fault == "synthetic_cleanup_pending"
            else {
                "blank_observations_received": 3,
                "appcontainer_token_verified": True,
            }
        )
    assert drop_reads == (
        [("S-1-15-2-123-456-789", "1.1.1.1")]
        if fault
        in (
            "udp_drop",
            "udp_drop_read_unavailable",
            "collection_success",
            "collection_restore_failed",
        )
        else []
    )
    assert collection_events == (
        ["enable", "restore"] if fault and fault.startswith("collection_") else []
    )
    if fault and fault.startswith("collection_"):
        assert set(report["event_collection"]) == {"udp-public-ipv4"}
    if fault == "udp_drop":
        assert report["public_probes"]["udp-public-ipv4"] == {
            "baseline_code": 0,
            "isolated_code": 2,
            "status": "denied",
            "evidence_kind": "wfp_outbound_drop",
        }
