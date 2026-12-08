"""Opt-in webcam-only policy and background synthetic check. Never captures a camera."""

import argparse
import json
import math
import os
import socket
import subprocess
import time
from contextlib import ExitStack, nullcontext
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from gaze_mouse.camera_session import CameraPurpose, CameraSession, CameraState
from gaze_mouse.camera_worker import camera_environment
from gaze_mouse.isolation_workspace import IsolationWorkspace
from gaze_mouse.network_evidence import read_udp_drops
from gaze_mouse.windows_event_collection import TemporaryEventCollection
from gaze_mouse.windows_isolation import DeviceAccess
from gaze_mouse.windows_process import CameraLaunchCleanupError, WindowsCameraProcess


def probe_result(baseline: int, isolated: int) -> dict:
    """A missing host route is not proof that the isolation policy denied access."""
    return {
        "baseline_code": baseline,
        "isolated_code": isolated,
        "status": "denied"
        if baseline == 0 and isolated == 1
        else "baseline_unavailable"
        if baseline != 0
        else "failed",
    }


def isolated_probe(executable, arguments, isolation, workspace, *, timeout=8):
    if type(timeout) not in (float, int) or not math.isfinite(timeout) or not 0 < timeout <= 8:
        raise ValueError("invalid_isolated_probe_timeout")
    deadline = time.monotonic() + timeout
    environment = camera_environment()
    environment.update(TEMP=str(isolation.temporary), TMP=str(isolation.temporary))
    try:
        process = WindowsCameraProcess(
            [str(executable), *arguments], environment, isolation=isolation.policy
        )
    except CameraLaunchCleanupError as error:
        try:
            error.process.close()
        finally:
            if not error.process.closed:
                workspace.retain_for_review()
            raise RuntimeError("socket_probe_launch_cleanup_unconfirmed") from error
    try:
        if not process.isolation_verified:
            raise RuntimeError("unverified_network_probe")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise subprocess.TimeoutExpired([str(executable), *arguments], timeout)
        return process.wait(timeout=remaining)
    finally:
        try:
            process.close()
        finally:
            if not process.closed:
                workspace.retain_for_review()
            process.stdin.close()
            process.stdout.close()


def check(
    package: Path,
    work: Path,
    *,
    device: DeviceAccess,
    synthetic: bool,
    wfp_drops: bool = False,
    temporary_collection: bool = False,
    capability_drops: bool = False,
) -> dict:
    if temporary_collection and not wfp_drops:
        raise ValueError("temporary_collection_requires_drop_check")
    if capability_drops and not temporary_collection:
        raise ValueError("capability_drops_require_temporary_collection")
    root = Path(__file__).resolve().parents[1]
    workspace = IsolationWorkspace(package, work, device=device)
    report = {
        "check_kind": "webcam-only-network-and-synthetic",
        "device_access": device.value,
        "network_capabilities_requested": False,
        "camera_opened": False,
        "real_input_sent": False,
        "firewall_changed": False,
        "network_privacy_verified": False,
        "camera_capture_authorized": False,
    }
    stage = "preparing"
    started = time.monotonic()
    try:
        with workspace.prepared() as isolation:
            stage = "compile_socket_helper"
            helper = workspace.directory / "IsolationSocketProbe.exe"
            subprocess.run(
                [
                    str(
                        Path(os.environ["SystemRoot"])
                        / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
                    ),
                    "/nologo",
                    "/target:exe",
                    "/platform:x64",
                    "/debug-",
                    f"/out:{helper}",
                    str(root / "scripts/IsolationSocketProbe.cs"),
                ],
                check=True,
                timeout=30,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            stage = "network_probes"
            probes = {}
            for mode in (
                "public-ipv4",
                "public-ipv6",
                "udp-public-ipv4",
                "udp-public-ipv6",
            ):
                arguments = ["--" + mode]
                baseline = subprocess.run(
                    [str(helper), *arguments],
                    timeout=6,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                ).returncode
                collection = None
                if temporary_collection and mode.startswith("udp-") and baseline == 0:
                    collection = TemporaryEventCollection(capability_drops=capability_drops)
                    report.setdefault("event_collection", {})[mode] = collection.report
                stage = "temporary_event_collection" if collection else "network_probes"
                journal = work / f"wfp-collection-{uuid4().hex}.jsonl"
                # Baseline/compilation/staging precede the brief global collection window.
                with collection.enabled(journal) if collection else nullcontext():
                    stage = "network_probes"
                    started_probe = datetime.now(UTC)
                    isolated = isolated_probe(helper, arguments, isolation, workspace)
                    finished_probe = datetime.now(UTC)
                    probes[mode] = probe_result(baseline, isolated)
                    report["public_probes"] = probes
                    if wfp_drops and mode.startswith("udp-") and baseline == 0 and isolated == 2:
                        address = "1.1.1.1" if mode.endswith("ipv4") else "2606:4700:4700::1111"
                        evidence = read_udp_drops(
                            helper, isolation.policy.sid, address, started_probe, finished_probe
                        )
                        report.setdefault("udp_drop_evidence", {})[mode] = evidence
                        if evidence["status"] == "drop_observed":
                            probes[mode]["status"] = "denied"
                            probes[mode]["evidence_kind"] = "wfp_outbound_drop"
            with ExitStack() as sockets:
                ports = []
                for family, address in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
                    server = sockets.enter_context(socket.socket(family, socket.SOCK_STREAM))
                    server.bind((address, 0))
                    server.listen(4)
                    ports.append(str(server.getsockname()[1]))
                baseline = subprocess.run(
                    [str(helper), *ports],
                    timeout=6,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                ).returncode
                isolated = isolated_probe(helper, ports, isolation, workspace)
                outcomes = (isolated // 16, isolated % 16)
                report["loopback_probe"] = {
                    "baseline_code": baseline,
                    "isolated_codes": list(outcomes),
                    "not_connected_within_2s": baseline == 0
                    and all(code in (1, 2) for code in outcomes),
                    "explicit_access_denied": baseline == 0 and outcomes == (1, 1),
                }
            # Unavailable IPv6 is disclosed, not counted as a successful denial test.
            if any(value["status"] == "failed" for value in probes.values()) or not all(
                probes[name]["status"] == "denied" for name in ("public-ipv4", "udp-public-ipv4")
            ):
                raise RuntimeError("public_network_policy_check_failed")
            if not report["loopback_probe"]["not_connected_within_2s"]:
                raise RuntimeError("loopback_policy_check_failed")
            report["supported_network_checks_passed"] = True
            report["all_public_families_denied"] = all(
                value["status"] == "denied" for value in probes.values()
            )
    except OSError, ValueError, RuntimeError, subprocess.SubprocessError:
        report["failure_stage"] = stage
    finally:
        report["network_workspace"] = workspace.report
        if workspace.directory is not None:
            report["network_trial"] = str(workspace.directory)
    cleanup = workspace.report
    if any(not state["restored_verified"] for state in report.get("event_collection", {}).values()):
        report["failure_stage"] = "temporary_event_collection"
    if not (
        cleanup.get("profile_removed")
        and cleanup.get("test_acl_removed")
        and cleanup.get("cleanup_observation", {}).get("status") == "no_residue_observed"
    ):
        report["failure_stage"] = "network_cleanup"
    if synthetic and "failure_stage" not in report:
        stage = "background_synthetic"
        session = CameraSession(0, package, work, purpose=CameraPurpose.SYNTHETIC_CHECK)
        try:
            session.start()
            if not session.wait(30):
                session.close()
                if not session.wait(20):
                    raise RuntimeError("synthetic_cleanup_pending")
                raise RuntimeError("synthetic_check_timeout")
            report["synthetic_session"] = session.diagnostics()
            if (
                session.state is not CameraState.CLOSED
                or report["synthetic_session"].get("blank_observations_received") != 3
                or not report["synthetic_session"].get("appcontainer_token_verified")
            ):
                raise RuntimeError("synthetic_session_check_failed")
        except OSError, ValueError, RuntimeError:
            report["failure_stage"] = stage
        finally:
            session.close()
            report["synthetic_session"] = session.diagnostics()
            report["synthetic_session_alive"] = session.is_alive()
            report["synthetic_cleanup_pending"] = session.is_alive() or bool(
                report["synthetic_session"].get("cleanup_deferred")
            )
    report["elapsed_ms"] = round((time.monotonic() - started) * 1000)
    report["passed"] = "failure_stage" not in report
    return report


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-temporary-profile", action="store_true")
    parser.add_argument("--public-network-check", action="store_true")
    parser.add_argument("--synthetic-session-check", action="store_true")
    parser.add_argument(
        "--wfp-drop-check",
        action="store_true",
        help="Read only this probe's existing UDP drop events; never enable tracing",
    )
    parser.add_argument(
        "--temporary-event-collection",
        action="store_true",
        help="Separately approved: briefly enable WFP event collection and restore its original value",
    )
    parser.add_argument(
        "--temporary-capability-drop-events",
        action="store_true",
        help="Separate approval: temporarily add only the capability-drop keyword, then restore",
    )
    parser.add_argument(
        "--device", choices=[device.value for device in DeviceAccess], default="webcam"
    )
    parser.add_argument("--package", type=Path, default=root / "dist/GazeMouse")
    parser.add_argument("--work", type=Path, default=root / "work")
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    if args.temporary_capability_drop_events and not args.temporary_event_collection:
        parser.error(
            "--temporary-capability-drop-events requires --temporary-event-collection and separate approval"
        )
    if args.temporary_event_collection and not args.wfp_drop_check:
        parser.error("--temporary-event-collection requires --wfp-drop-check and separate approval")
    if not args.allow_temporary_profile or not args.public_network_check:
        parser.error(
            "Explicit approval, --allow-temporary-profile and --public-network-check required"
        )
    report_path = args.report.absolute()
    if report_path.exists() or any(
        path.is_symlink() or path.is_junction() for path in (report_path, *report_path.parents)
    ):
        parser.error("Use a new, unlinked report path; existing evidence is preserved")
    if args.device != "webcam" and args.synthetic_session_check:
        parser.error("The synthetic session tests the webcam-only policy; choose --device webcam")
    report = check(
        args.package.absolute(),
        args.work.absolute(),
        device=DeviceAccess(args.device),
        synthetic=args.synthetic_session_check,
        wfp_drops=args.wfp_drop_check,
        temporary_collection=args.temporary_event_collection,
        capability_drops=args.temporary_capability_drop_events,
    )
    report_path.parent.mkdir(parents=True, exist_ok=True)
    with report_path.open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2)
    print(json.dumps(report, indent=2))
    print(f"Report: {report_path}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
