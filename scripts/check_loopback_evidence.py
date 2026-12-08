"""Approved localhost-only trial with existing WFP records. No camera/ML/global changes."""

import argparse
import ctypes
import hashlib
import json
import os
import subprocess
import tempfile
import uuid
from datetime import UTC, datetime
from pathlib import Path

from appcontainer_probe import WindowsContainer
from loopback_evidence import read_drop
from loopback_probe import ENDPOINTS, listeners

from gaze_mouse.isolation_state import CleanupJournal, CleanupPhase
from gaze_mouse.network_evidence import ProbeProtocol
from gaze_mouse.windows_isolation import AppContainerPolicy, DeviceAccess
from gaze_mouse.windows_profile import profile_environment
from gaze_mouse.windows_residue import WindowsResidueInspector


def parse_observations(raw):
    if len(raw) > 4096:
        raise ValueError("invalid_loopback_observations")

    def unique_fields(pairs):
        value = {}
        for key, item in pairs:
            if key in value:
                raise ValueError("duplicate_loopback_observation_fields")
            value[key] = item
        return value

    items = json.loads(raw, object_pairs_hook=unique_fields)
    if not isinstance(items, list) or len(items) != len(ENDPOINTS):
        raise ValueError("invalid_loopback_observations")
    for item, endpoint in zip(items, ENDPOINTS):
        if (
            not isinstance(item, dict)
            or set(item) != {"family", "transport", "result", "native_status"}
            or type(item["family"]) is not int
            or item["family"] != endpoint[4]
            or item["transport"] != endpoint[3]
            or item["result"]
            not in (
                "access_denied",
                "timeout",
                "error",
                "connected" if endpoint[3] == "tcp" else "sent",
            )
            or not (
                item["native_status"] is None
                or type(item["native_status"]) is int
                and 0 < item["native_status"] < 2**32
            )
            or item["result"] == "access_denied"
            and item["native_status"] != 10013
        ):
            raise ValueError("invalid_loopback_observations")
    return items


def denial_confirmed(observation, evidence):
    if observation["result"] == "access_denied" and observation["native_status"] == 10013:
        return True
    # A connected TCP stream cannot be excused by an earlier dropped packet.
    pending = "timeout" if observation["transport"] == "tcp" else "sent"
    return (
        observation["result"] == pending
        and evidence["status"] == "drop_observed"
        and type(evidence["matching_drops"]) is int
        and evidence["matching_drops"] > 0
    )


def run_trial(root):
    work = root / "work"
    work.mkdir(exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix="loopback-evidence-", dir=work))
    name = "GazeMouse.Probe." + uuid.uuid4().hex
    journal = CleanupJournal(directory, name)
    api = WindowsContainer()
    sid_text = None
    stage = "compile_local_helper"
    report = {
        "check_kind": "localhost-existing-wfp-evidence",
        "profile_name": name,
        "device_access": "webcam",
        "camera_opened": False,
        "mediapipe_inference_requested": False,
        "jev_used": False,
        "real_input_sent": False,
        "network_probe_requested": True,
        "public_address_contacted": False,
        "firewall_changed": False,
        "global_windows_settings_changed": False,
        "original_runtime_changed": False,
        "network_privacy_verified": False,
        "profile_created": False,
        "profile_removed": False,
        "test_acl_removed": False,
        "child_launch_attempted": False,
        "child_stopped": True,
        "cleanup_owner_retained": False,
    }
    helper = directory / "LoopbackSocketProbe.exe"
    source = root / "scripts/LoopbackSocketProbe.cs"
    acl_tool = str(Path(os.environ["SystemRoot"]) / "System32/icacls.exe")
    try:
        if any(path.is_symlink() or path.is_junction() for path in (source, *source.parents)):
            raise ValueError("linked_local_helper_source")
        compiler = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
        subprocess.run(
            [
                str(compiler),
                "/nologo",
                "/target:exe",
                "/platform:x64",
                "/debug-",
                f"/out:{helper}",
                str(source),
            ],
            check=True,
            timeout=30,
            capture_output=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        report["helper_source_sha256"] = hashlib.sha256(source.read_bytes()).hexdigest()
        report["helper_sha256"] = hashlib.sha256(helper.read_bytes()).hexdigest()
        stage = "create_fresh_profile"
        journal.mark(CleanupPhase.PROFILE_CREATING)
        with api.profile(name, device=DeviceAccess.WEBCAM) as sid:
            sid_text = api.sid_text(sid)
            policy = AppContainerPolicy(sid_text, DeviceAccess.WEBCAM)
            journal.mark(CleanupPhase.PROFILE_CREATED, sid=sid_text)
            try:
                stage = "grant_trial_rx"
                journal.mark(CleanupPhase.ACL_GRANTING)
                subprocess.run(
                    [acl_tool, str(directory), "/grant:r", "*" + sid_text + ":(OI)(CI)(RX)"],
                    check=True,
                    timeout=10,
                    capture_output=True,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                journal.mark(CleanupPhase.ACTIVE)
                temporary, environment = profile_environment(api, sid)
                log = temporary / "loopback-observations.json"
                stage = "localhost_baseline"
                with listeners() as ports:
                    report["loopback_baseline_verified"] = True
                    stage = "isolated_localhost_probe"
                    report["child_launch_attempted"] = True
                    started = datetime.now(UTC)
                    code = api.run(
                        helper,
                        list(map(str, ports)),
                        sid,
                        timeout_ms=8000,
                        environment=environment,
                        log_path=log,
                        policy=policy,
                    )
                    finished = datetime.now(UTC)
                    if code != 0:
                        raise RuntimeError("local_helper_did_not_complete")
                    observations = parse_observations(log.read_bytes())
                    report["appcontainer_token_verified"] = True
                    stage = "read_existing_scoped_drops"
                    outcomes = []
                    for endpoint, port, observation in zip(ENDPOINTS, ports, observations):
                        evidence = read_drop(
                            helper,
                            sid_text,
                            endpoint[2],
                            port,
                            ProbeProtocol.TCP if endpoint[3] == "tcp" else ProbeProtocol.UDP,
                            started,
                            finished,
                        )
                        outcomes.append(
                            {
                                **observation,
                                "drop_evidence": evidence,
                                "denial_confirmed": denial_confirmed(observation, evidence),
                            }
                        )
                    report["loopback_outcomes"] = outcomes
                    report["loopback_access_denial_verified"] = all(
                        item["denial_confirmed"] for item in outcomes
                    )
            finally:
                report["child_stopped"] = (
                    not report["child_launch_attempted"] or api.last_child_stopped
                )
                try:
                    if not report["child_stopped"]:
                        raise RuntimeError("local_helper_shutdown_unconfirmed")
                    subprocess.run(
                        [acl_tool, str(directory), "/remove:g", "*" + sid_text],
                        check=True,
                        timeout=10,
                        capture_output=True,
                        creationflags=subprocess.CREATE_NO_WINDOW,
                    )
                    report["test_acl_removed"] = True
                    journal.mark(CleanupPhase.ACL_REMOVED)
                except OSError, RuntimeError, subprocess.SubprocessError:
                    api.retain_for_review()
                    report["cleanup_owner_retained"] = True
                    raise
    except OSError, RuntimeError, ValueError, subprocess.SubprocessError:
        report["failure_stage"] = stage
        report["failure_reason"] = "local_trial_or_scoped_query_incomplete"
    finally:
        report.update(profile_created=api.profile_created, profile_removed=api.profile_removed)
        if report["profile_removed"] and report["test_acl_removed"]:
            journal.mark(CleanupPhase.COMPLETE)
    if sid_text is not None:
        try:
            report["cleanup_observation"] = WindowsResidueInspector(
                Path(os.environ["LOCALAPPDATA"]) / "Packages"
            ).inspect(directory, name, sid_text)
        except OSError:
            report["cleanup_observation"] = {"status": "unknown"}
    report["passed"] = (
        report.get("loopback_access_denial_verified") is True
        and report["child_stopped"]
        and report["profile_removed"]
        and report["test_acl_removed"]
        and report.get("cleanup_observation", {}).get("status") == "no_residue_observed"
        and "failure_stage" not in report
    )
    with (directory / "report.json").open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2)
    return (0 if report["passed"] else 1), directory / "report.json"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-temporary-profile", action="store_true")
    parser.add_argument("--read-existing-wfp-events", action="store_true")
    args = parser.parse_args()
    if not args.allow_temporary_profile or not args.read_existing_wfp_events:
        parser.error(
            "Explicit profile/local-traffic and existing-event-read approvals are required"
        )
    if os.name != "nt" or not ctypes.windll.shell32.IsUserAnAdmin():
        parser.error("Use administrator PowerShell; no Windows changes have been made")
    root = Path(__file__).resolve().parents[1]
    if any(
        path.is_symlink() or path.is_junction() for path in (root, *root.parents, root / "work")
    ):
        parser.error("Use an unlinked project and work directory")
    code, report = run_trial(root)
    print(report.read_text(encoding="utf-8"))
    print(f"Report: {report}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
