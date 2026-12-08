"""Approved fresh AppContainer profile/WFP filter trial, with no worker or traffic.

Only this process's newly created, capability-free profile and four exact SID
filters are touched. Nonpersistent filters require explicit cleanup: killing the
process can leave trial objects behind. Protected records are metadata, not
authority for a later process to delete objects. The app's native gate stays on.
"""

import argparse
import ctypes as c
import json
import os
import time
from dataclasses import asdict
from pathlib import Path
from uuid import uuid4

from gaze_mouse.camera_network_policy_design import FilterRecord, PackageBlockFilter, PolicyLifetime
from gaze_mouse.camera_policy_journal import (
    JournalPhase,
    ProtectedPolicyJournal,
    WindowsJournalCodec,
)
from gaze_mouse.windows_camera_policy import (
    LAYERS,
    CameraPolicyError,
    FilterReadback,
    OwnershipPlan,
    WindowsCameraPolicy,
)
from gaze_mouse.windows_isolation import AppContainerPolicy
from gaze_mouse.windows_policy_types import bind_native_api
from gaze_mouse.windows_profile import WindowsProfile


def is_administrator():
    if os.name != "nt":
        return False
    shell = c.WinDLL("shell32", use_last_error=True)
    shell.IsUserAnAdmin.argtypes = []
    shell.IsUserAnAdmin.restype = c.c_int32
    return bool(shell.IsUserAnAdmin())


def checkpoint(path, report, *, initial=False):
    if any(item.is_symlink() or item.is_junction() for item in (path, *path.parents)):
        raise ValueError("trial_report_link_rejected")
    with path.open("x" if initial else "w", encoding="utf-8") as output:
        json.dump(report, output, indent=2)
        output.flush()
        os.fsync(output.fileno())


def failure(report, stage, error, *, default_reason="profile_filter_trial_failed"):
    if isinstance(error, BaseExceptionGroup):
        for nested in error.exceptions:
            failure(report, stage, nested, default_reason=default_reason)
        return
    detail = {"stage": stage, "reason": default_reason}
    if isinstance(error, CameraPolicyError):
        detail["reason"] = str(error)
        if error.native_status is not None:
            detail["native_status"] = error.native_status
        if error.readback is not None:
            detail["mismatched_fields"] = list(error.readback.mismatched_fields)
            name = (
                "filter_readback"
                if isinstance(error.readback, FilterReadback)
                else "sublayer_readback"
            )
            detail[name] = asdict(error.readback)
    elif isinstance(error, OSError):
        status = error.winerror if getattr(error, "winerror", None) is not None else error.errno
        if status is not None:
            detail["native_status"] = status
    report["failures"].append(detail)


def check(directory: Path, *, approved=False):
    report = {
        "check_kind": "fresh-profile-filter-trial",
        "trial_id": uuid4().hex,
        "approved_profile_filter_trial": approved is True,
        "administrator": False,
        "profile_created": False,
        "profile_removed": False,
        "profile_retained_for_review": False,
        "wfp_changes_attempted": False,
        "wfp_objects_created": False,
        "filter_count_added": 0,
        "filter_readback_verified": False,
        "owned_wfp_cleanup_verified": False,
        "protected_journal_verified": False,
        "worker_launched": False,
        "camera_opened": False,
        "mediapipe_inference_requested": False,
        "network_probe_requested": False,
        "real_input_sent": False,
        "global_wfp_options_changed": False,
        "existing_firewall_rules_changed": False,
        "acl_changed": False,
        "application_native_gate_disabled": False,
        "network_privacy_verified": False,
        "failures": [],
        "stage": "preflight",
        "finished": False,
        "passed": False,
    }
    report_path = directory / "report.json"
    checkpoint(report_path, report, initial=True)
    started = time.monotonic()
    profile = engine = codec = None

    def stage(name):
        report["stage"] = name
        checkpoint(report_path, report)

    try:
        if approved is not True:
            raise CameraPolicyError("profile_filter_trial_requires_explicit_approval")
        stage("administrator_check")
        report["administrator"] = is_administrator()
        if not report["administrator"]:
            raise CameraPolicyError("profile_filter_trial_requires_administrator")
        stage("journal_setup")
        codec = WindowsJournalCodec()
        journal = ProtectedPolicyJournal(directory, codec)
        profile = WindowsProfile()
        stage("create_fresh_profile")
        with profile.profile("GazeMouse.PolicyProbe." + report["trial_id"]) as sid:
            report["profile_created"] = profile.profile_created
            # Retain before the first WFP operation, so even interruption during
            # cleanup cannot trigger unconditional profile deletion.
            profile.retain_for_review()
            try:
                # This held SID originates in successful CreateAppContainerProfile,
                # never CLI/file input or an existing/reused profile.
                stage("owned_plan")
                plan = OwnershipPlan(
                    AppContainerPolicy(profile.sid_text(sid)), PolicyLifetime.NONPERSISTENT
                )
                report["journal_session"] = plan.session.hex
                stage("open_engine")
                engine = WindowsCameraPolicy(plan, journal, api=bind_native_api())
                engine.open_nonpersistent()
                stage("add_filters")
                report["wfp_changes_attempted"] = True
                checkpoint(report_path, report)
                engine.begin()
                report["wfp_objects_created"] = True
                records = []
                for layer in LAYERS:
                    specification = PackageBlockFilter(layer, plan.profile.sid)
                    records.append(FilterRecord(engine.add(specification), specification))
                    report["filter_count_added"] = len(records)
                expected = tuple(records)
                identifiers = tuple(record.identifier for record in expected)
                # Validate returned native identity inside the transaction first,
                # so a readback mismatch can be rolled back before commit.
                stage("precommit_readback")
                if engine.read_filters(identifiers) != expected:
                    raise CameraPolicyError("camera_policy_trial_readback_incomplete")
                stage("commit_filters")
                engine.commit()
                stage("committed_readback")
                if engine.read_filters(identifiers) != expected:
                    raise CameraPolicyError("camera_policy_trial_readback_incomplete")
                report["filter_readback_verified"] = True
            finally:
                # Also executed for cancellation/KeyboardInterrupt. No worker is
                # created, so this cleanup makes no claim about Job quiescence.
                try:
                    if engine is not None:
                        report["cleanup_stage"] = "remove_owned_wfp_objects"
                        engine.remove_owned_filters_and_close()
                    report["owned_wfp_cleanup_verified"] = True
                    profile.allow_removal_after_cleanup()
                except (OSError, ValueError, RuntimeError) as error:
                    failure(report, "owned_wfp_cleanup", error)
                finally:
                    report["profile_retained_for_review"] = profile.retained_for_review
            if report["filter_readback_verified"] and report["owned_wfp_cleanup_verified"]:
                stage("read_protected_journal")
                history = journal.read(plan)
                if history[-1].phase is not JournalPhase.COMPLETE:
                    raise CameraPolicyError("camera_policy_trial_journal_incomplete")
                report["protected_journal_verified"] = True
            stage("remove_fresh_profile")
    except (OSError, ValueError, RuntimeError) as error:
        failure(report, report["stage"], error)
    finally:
        if profile is not None:
            report["profile_created"] = profile.profile_created
            report["profile_removed"] = profile.profile_removed
            report["profile_retained_for_review"] = profile.retained_for_review
        if codec is not None:
            try:
                codec.close()
            except (OSError, ValueError, RuntimeError) as error:
                failure(report, "journal_crypto_cleanup", error)
        report["elapsed_ms"] = round((time.monotonic() - started) * 1000)
        report["finished"] = True
        report["passed"] = not report["failures"] and all(
            report[key]
            for key in (
                "filter_readback_verified",
                "owned_wfp_cleanup_verified",
                "protected_journal_verified",
                "profile_removed",
            )
        )
        checkpoint(report_path, report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-temporary-profile-filters", action="store_true")
    parser.add_argument("--output-directory", type=Path, required=True)
    args = parser.parse_args()
    if not args.allow_temporary_profile_filters:
        parser.error(
            "Explicit approval is required for creating/removing temporary profile and filters"
        )
    directory = args.output_directory.absolute()
    if directory.with_name(directory.name + ".cancelled").exists():
        parser.error("This launch was cancelled; use a fresh trial directory")
    if directory.exists() or any(
        path.is_symlink() or path.is_junction() for path in (directory, *directory.parents)
    ):
        parser.error("Use a fresh, unlinked directory; previous evidence must not be overwritten")
    directory.mkdir()
    report = check(directory, approved=True)
    print(json.dumps(report, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
