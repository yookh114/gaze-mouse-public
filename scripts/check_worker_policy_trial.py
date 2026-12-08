"""Approved fresh-profile policy trial with a camera worker that is never resumed.

Only a new runtime copy receives RX. The product's suspended preparation path
owns the child Job and four exact-SID nonpersistent filters; it stops the whole
Job before removing policy and closing handles. No camera or inference. Separate
network approval permits only the fixed synthetic socket helper and drop query.
Uncertain cleanup retains the trial profile/ACL and evidence for review, not
authority for a later process to delete objects. The product gates stay enabled.
"""

import argparse
import json
import os
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from check_loopback_evidence import parse_observations
from check_policy_trial import checkpoint, failure, is_administrator
from loopback_evidence import read_policy_drop
from loopback_probe import ENDPOINTS, listeners

from gaze_mouse.camera_network_policy_design import PolicyLifetime, PreparationState
from gaze_mouse.camera_policy_journal import (
    JournalPhase,
    ProtectedPolicyJournal,
    WindowsJournalCodec,
)
from gaze_mouse.camera_worker import CameraWorker, camera_environment
from gaze_mouse.isolation_workspace import IsolationWorkspace
from gaze_mouse.network_evidence import PUBLIC_DNS, ProbeProtocol, read_policy_drops
from gaze_mouse.windows_camera_policy import CameraPolicyError, OwnershipPlan, WindowsCameraPolicy
from gaze_mouse.windows_isolation import DeviceAccess
from gaze_mouse.windows_policy_types import bind_native_api
from gaze_mouse.windows_process import CameraLaunchCleanupError, WindowsCameraProcess


def stop_network_helper(process, workspace, report):
    """A helper Job must be empty before any shared SID policy can be removed."""
    report["network_helper_cleanup_pending"] = True
    try:
        process.stop_and_wait()
        process.close()
        if not process.closed or not (process.stdin.closed and process.stdout.closed):
            raise CameraPolicyError("network_helper_handles_unconfirmed")
    except BaseException:
        report["cleanup_owner_retained"] = True
        workspace.retain_for_review()
        raise
    report["network_helper_cleanup_pending"] = False
    report["network_helpers_cleaned"] += 1


def network_probe(executable, arguments, isolation, workspace, report):
    environment = camera_environment()
    environment.update(TEMP=str(isolation.temporary), TMP=str(isolation.temporary))
    started = datetime.now(UTC)
    deadline = time.monotonic() + 8
    report["network_probe_requested"] = True
    try:
        process = WindowsCameraProcess(
            [str(executable), *arguments], environment, isolation=isolation.policy
        )
    except CameraLaunchCleanupError as original:
        try:
            stop_network_helper(original.process, workspace, report)
        except BaseException as cleanup:
            raise BaseExceptionGroup(
                "network_helper_launch_and_cleanup_failed", [original, cleanup]
            )
        raise
    report["network_helpers_launched"] += 1
    try:
        if not process.isolation_verified:
            raise CameraPolicyError("unverified_network_helper")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise CameraPolicyError("network_helper_launch_timeout")
        code = process.wait(timeout=remaining)
        finished = datetime.now(UTC)
        # End every owned writer before reading to EOF, while the SID policy stays active.
        process.stop_and_wait()
        output = process.stdout.read(4097)
        if len(output) > 4096:
            raise CameraPolicyError("network_helper_output_too_large")
    except BaseException as original:
        try:
            stop_network_helper(process, workspace, report)
        except BaseException as cleanup:
            raise BaseExceptionGroup("network_helper_and_cleanup_failed", [original, cleanup])
        raise
    else:
        stop_network_helper(process, workspace, report)
    return code, started, finished, output


def check_network_policy(worker, engine, isolation, workspace, report, stage):
    """Fixed TCP/UDP v4/v6 probes only; no outside baseline or collection changes."""
    stage("compile_network_helper")
    helper = workspace.directory / "IsolationSocketProbe.exe"
    subprocess.run(
        [
            str(Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"),
            "/nologo",
            "/target:exe",
            "/platform:x64",
            "/debug-",
            f"/out:{helper}",
            str(Path(__file__).with_name("IsolationSocketProbe.cs")),
        ],
        check=True,
        timeout=30,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    for protocol in ProbeProtocol:
        for family, address in zip(("ipv4", "ipv6"), PUBLIC_DNS, strict=True):
            mode = ("udp-" if protocol is ProbeProtocol.UDP else "") + "public-" + family
            stage("probe_" + mode)
            # poll() checks the prepared owner's exact inventory and suspended
            # camera before this separate capability-free helper is launched.
            if worker.poll() is not None:
                raise CameraPolicyError("network_trial_camera_owner_exited")
            code, started, finished, _ = network_probe(
                helper, ["--" + mode], isolation, workspace, report
            )
            stage("read_drop_" + mode)
            evidence = read_policy_drops(
                helper, engine, address, started, finished, protocol=protocol
            )
            result = {"isolated_code": code, "drop_evidence": evidence, "status": "inconclusive"}
            if code == 0:
                result["status"] = "traffic_succeeded"
            elif code in (1, 2) and evidence["status"] == "drop_observed":
                result["status"] = "owned_filter_drop_observed"
            report["network_probes"][mode] = result
            stage("record_drop_" + mode)
    report["owned_network_drops_verified"] = all(
        result["status"] == "owned_filter_drop_observed"
        for result in report["network_probes"].values()
    )
    if not report["owned_network_drops_verified"]:
        raise CameraPolicyError("network_trial_drop_evidence_incomplete")


def check_localhost_policy(worker, engine, isolation, workspace, report, stage):
    """Same webcam token and product policy; fixed localhost only, no public route needed."""
    stage("compile_localhost_helper")
    helper = workspace.directory / "LoopbackSocketProbe.exe"
    source = Path(__file__).with_name("LoopbackSocketProbe.cs")
    if any(path.is_symlink() or path.is_junction() for path in (source, *source.parents)):
        raise CameraPolicyError("linked_localhost_helper_source")
    subprocess.run(
        [
            str(Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"),
            "/nologo",
            "/target:exe",
            "/platform:x64",
            "/debug-",
            f"/out:{helper}",
            str(source),
        ],
        check=True,
        timeout=30,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    stage("localhost_baseline")
    with listeners() as ports:
        report["localhost_baseline_verified"] = True
        stage("isolated_localhost_policy_probe")
        if worker.poll() is not None:
            raise CameraPolicyError("network_trial_camera_owner_exited")
        code, started, finished, output = network_probe(
            helper, list(map(str, ports)), isolation, workspace, report
        )
        if code != 0:
            raise CameraPolicyError("localhost_policy_helper_incomplete")
        observations = parse_observations(output)
        for endpoint, port, observation in zip(ENDPOINTS, ports, observations, strict=True):
            address, transport, family = endpoint[2:]
            mode = f"localhost-{transport}-ipv{family}"
            stage("read_drop_" + mode)
            evidence = read_policy_drop(
                helper,
                engine,
                address,
                port,
                ProbeProtocol.TCP if transport == "tcp" else ProbeProtocol.UDP,
                started,
                finished,
            )
            pending = "timeout" if transport == "tcp" else "sent"
            matched = (
                observation["result"] in ("access_denied", pending)
                and evidence["status"] == "drop_observed"
                and evidence["matching_drops"] > 0
            )
            report["network_probes"][mode] = {
                **observation,
                "drop_evidence": evidence,
                "status": (
                    "owned_filter_drop_observed"
                    if matched
                    else "traffic_succeeded"
                    if observation["result"] == "connected"
                    else "inconclusive"
                ),
            }
    report["owned_network_drops_verified"] = all(
        result["status"] == "owned_filter_drop_observed"
        for result in report["network_probes"].values()
    )
    if not report["owned_network_drops_verified"]:
        raise CameraPolicyError("localhost_policy_drop_evidence_incomplete")


def close_worker(worker, workspace, report):
    """No profile/ACL removal unless the product owner confirms complete cleanup."""
    report["cleanup_stage"] = "stop_worker_then_remove_owned_policy"
    report["worker_launched"] = worker.process is not None
    try:
        worker.close()
        state = worker.policy_report()
        report["cleanup_owner_retained"] = state["cleanup_owner_retained"]
        if (
            state["state"] != PreparationState.CLOSED.value
            or state["session_retained"]
            or state["cleanup_owner_retained"]
        ):
            raise CameraPolicyError("worker_policy_trial_cleanup_unconfirmed")
        report["owned_wfp_cleanup_verified"] = True
        process = worker.process
        report["worker_stopped"] = state["worker_stopped"] and (
            process is None or process.poll() is not None
        )
        report["worker_handles_closed"] = process is None or process.closed
        report["pipes_closed"] = process is None or (process.stdin.closed and process.stdout.closed)
        if not all(
            report[key] for key in ("worker_stopped", "worker_handles_closed", "pipes_closed")
        ):
            raise CameraPolicyError("worker_policy_trial_handles_unconfirmed")
    except BaseException:
        report["cleanup_owner_retained"] = True
        workspace.retain_for_review()
        raise


def check(
    directory: Path,
    package: Path,
    *,
    approved=False,
    approved_network_trial=False,
    approved_localhost_trial=False,
):
    report = {
        "check_kind": "fresh-profile-suspended-worker-policy-trial",
        "trial_id": uuid4().hex,
        "approved_suspended_worker_trial": approved is True,
        "administrator": False,
        "runtime_copy_created": False,
        "trial_copy_directory_created": False,
        "profile_created": False,
        "profile_removed": False,
        "test_acl_removed": False,
        "policy_preparation_attempted": False,
        "worker_launched": False,
        "worker_suspended_owner_verified": False,
        "worker_token_and_job_verified": False,
        "worker_resume_requested": False,
        "independent_suspension_attestation": False,
        "prepared_inert": False,
        "filter_count_verified": 0,
        "filter_readback_verified": False,
        "health_check_verified": False,
        "worker_stopped": False,
        "worker_handles_closed": False,
        "pipes_closed": False,
        "owned_wfp_cleanup_verified": False,
        "cleanup_owner_retained": False,
        "protected_journal_verified": False,
        "camera_opened": False,
        "camera_capture_authorized": False,
        "mediapipe_inference_requested": False,
        "network_probe_requested": False,
        "real_input_sent": False,
        "global_wfp_options_changed": False,
        "existing_firewall_rules_changed": False,
        "original_package_acl_changed": False,
        "application_native_gate_disabled": False,
        "network_privacy_verified": False,
        "failures": [],
        "stage": "preflight",
        "finished": False,
        "passed": False,
    }
    report_path = directory / "report.json"
    if approved_network_trial is True or approved_localhost_trial is True:
        report.update(
            check_kind="fresh-profile-suspended-camera-and-network-policy-trial",
            approved_network_trial=True,
            network_helpers_launched=0,
            network_helpers_cleaned=0,
            network_helper_cleanup_pending=False,
            network_probes={},
            owned_network_drops_verified=False,
        )
        if approved_localhost_trial is True:
            report.update(
                check_kind="fresh-webcam-profile-suspended-worker-localhost-policy-trial",
                approved_network_trial=False,
                approved_localhost_policy_trial=True,
                device_access="webcam",
                public_address_probe_requested=False,
                localhost_baseline_verified=False,
            )
    checkpoint(report_path, report, initial=True)
    started = time.monotonic()
    workspace = codec = None

    def stage(name):
        report["stage"] = name
        checkpoint(report_path, report)

    try:
        if approved is not True:
            raise CameraPolicyError("suspended_worker_trial_requires_explicit_approval")
        if type(approved_network_trial) is not bool:
            raise CameraPolicyError("network_policy_trial_requires_explicit_approval")
        if type(approved_localhost_trial) is not bool:
            raise CameraPolicyError("localhost_policy_trial_requires_explicit_approval")
        if approved_network_trial and approved_localhost_trial:
            raise CameraPolicyError("network_policy_trial_modes_must_be_separate")
        stage("administrator_check")
        report["administrator"] = is_administrator()
        if not report["administrator"]:
            raise CameraPolicyError("suspended_worker_trial_requires_administrator")
        stage("prepare_workspace")
        workspace = (
            IsolationWorkspace(package, directory, device=DeviceAccess.WEBCAM)
            if approved_localhost_trial
            else IsolationWorkspace(package, directory)
        )
        with workspace.prepared() as isolation:
            report["runtime_copy_created"] = True
            if approved_localhost_trial and isolation.policy.device is not DeviceAccess.WEBCAM:
                raise CameraPolicyError("localhost_policy_trial_requires_webcam_profile")
            stage("journal_setup")
            # Metadata stays outside the trial child's RX directory.
            codec = WindowsJournalCodec()
            journal = ProtectedPolicyJournal(directory, codec)
            plan = OwnershipPlan(isolation.policy, PolicyLifetime.NONPERSISTENT)
            report["journal_session"] = plan.session.hex
            engine = WindowsCameraPolicy(plan, journal, api=bind_native_api())
            worker = CameraWorker(
                0, isolation.runtime / "_internal/models/face_landmarker.task", isolation=isolation
            )
            try:
                stage("prepare_suspended_worker")
                report["policy_preparation_attempted"] = True
                worker.prepare_policy(engine)
                report["worker_launched"] = worker.process is not None
                state = worker.policy_report()
                if (
                    state["state"] != PreparationState.PREPARED.value
                    or not state["filter_readback_verified"]
                    or worker.reader is not None
                    or worker.started_at is not None
                ):
                    raise CameraPolicyError("suspended_worker_trial_not_prepared")
                report["prepared_inert"] = report["filter_readback_verified"] = True
                report["filter_count_verified"] = state["planned_filter_count"]
                stage("verify_suspended_owner")
                worker.verify_suspended(isolation.policy)
                report["worker_suspended_owner_verified"] = True
                report["worker_token_and_job_verified"] = True
                stage("prepared_health_check")
                if (
                    worker.poll() is not None
                    or not worker.policy_report()["filter_readback_verified"]
                ):
                    raise CameraPolicyError("suspended_worker_trial_health_failed")
                report["health_check_verified"] = True
                if approved_network_trial:
                    check_network_policy(worker, engine, isolation, workspace, report, stage)
                elif approved_localhost_trial:
                    check_localhost_policy(worker, engine, isolation, workspace, report, stage)
            except BaseException as original:
                if report.get("network_helper_cleanup_pending", False):
                    # Removing the shared SID policy while a helper may still be
                    # running is unsafe. Keep the camera owner and its policy too.
                    raise
                try:
                    close_worker(worker, workspace, report)
                except BaseException as cleanup:
                    raise BaseExceptionGroup(
                        "suspended_worker_trial_and_cleanup_failed", [original, cleanup]
                    ) from None
                raise
            else:
                close_worker(worker, workspace, report)
            stage("read_protected_journal")
            if journal.read(plan)[-1].phase is not JournalPhase.COMPLETE:
                raise CameraPolicyError("suspended_worker_trial_journal_incomplete")
            report["protected_journal_verified"] = True
            stage("remove_fresh_profile_and_acl")
    except (OSError, ValueError, RuntimeError, ExceptionGroup) as error:
        failed_stage = (
            workspace.stage
            if workspace is not None and report["stage"] == "prepare_workspace"
            else report["stage"]
        )
        failure(report, failed_stage, error, default_reason="suspended_worker_trial_failed")
    finally:
        if workspace is not None:
            report["trial_copy_directory_created"] = workspace.directory is not None
            # Keep raw profile/SID/path data in its existing local cleanup journal,
            # not in this aggregate report.
            for key in ("profile_created", "profile_removed", "test_acl_removed"):
                report[key] = workspace.report[key]
            report["profile_retained_for_review"] = bool(
                workspace.report.get("cleanup_deferred", False)
            )
            report["cleanup_observation"] = workspace.report.get(
                "cleanup_observation", {"status": "not_checked"}
            )
        if codec is not None:
            try:
                codec.close()
            except (OSError, ValueError, RuntimeError) as error:
                failure(
                    report,
                    "journal_crypto_cleanup",
                    error,
                    default_reason="suspended_worker_trial_failed",
                )
        report["elapsed_ms"] = round((time.monotonic() - started) * 1000)
        report["finished"] = True
        report["passed"] = (
            not report["failures"]
            and all(
                report[key]
                for key in (
                    "worker_launched",
                    "prepared_inert",
                    "worker_suspended_owner_verified",
                    "worker_token_and_job_verified",
                    "filter_readback_verified",
                    "health_check_verified",
                    "worker_stopped",
                    "worker_handles_closed",
                    "pipes_closed",
                    "owned_wfp_cleanup_verified",
                    "protected_journal_verified",
                    "profile_removed",
                    "test_acl_removed",
                )
            )
            and not report["cleanup_owner_retained"]
            and report["filter_count_verified"] == 4
            and report.get("cleanup_observation", {}).get("status") == "no_residue_observed"
            and (
                not (approved_network_trial or approved_localhost_trial)
                or (
                    report["owned_network_drops_verified"]
                    and len(report["network_probes"]) == 4
                    and report["network_helpers_launched"]
                    == report["network_helpers_cleaned"]
                    == (1 if approved_localhost_trial else 4)
                    and not report["network_helper_cleanup_pending"]
                    and (not approved_localhost_trial or report["localhost_baseline_verified"])
                )
            )
        )
        checkpoint(report_path, report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-suspended-worker-trial", action="store_true")
    parser.add_argument("--allow-network-policy-trial", action="store_true")
    parser.add_argument("--allow-localhost-policy-trial", action="store_true")
    parser.add_argument("--package-directory", type=Path, required=True)
    parser.add_argument("--output-directory", type=Path, required=True)
    args = parser.parse_args()
    if not args.allow_suspended_worker_trial:
        parser.error("Explicit approval is required for temporary profile/ACL/policy and worker")
    if args.allow_network_policy_trial and args.allow_localhost_policy_trial:
        parser.error("Public and localhost trial approvals must not be combined")
    directory = args.output_directory.absolute()
    if directory.with_name(directory.name + ".cancelled").exists():
        parser.error("This launch was cancelled; use a fresh trial directory")
    if directory.exists() or any(
        path.is_symlink() or path.is_junction() for path in (directory, *directory.parents)
    ):
        parser.error("Use a fresh, unlinked directory; previous evidence must not be overwritten")
    directory.mkdir()
    report = check(
        directory,
        args.package_directory.absolute(),
        approved=True,
        approved_network_trial=args.allow_network_policy_trial,
        approved_localhost_trial=args.allow_localhost_policy_trial,
    )
    print(json.dumps(report, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
