"""Opt-in parent/helper job queries only; no WFP engine or restoration request."""

import argparse
import json
import subprocess
import time
from pathlib import Path

from gaze_mouse.wfp_guard import _helper_command
from gaze_mouse.windows_job_diagnostics import JobSnapshot, read_current_job


def check() -> dict:
    report = {
        "check_kind": "job-lifetime-readonly",
        "windows_settings_written": False,
        "wfp_engine_opened": False,
        "camera_opened": False,
        "mediapipe_inference_requested": False,
        "network_probe_requested": False,
        "real_input_sent": False,
        "firewall_changed": False,
        "job_policy_changed": False,
        "independent_lifetime_verified": False,
        "network_privacy_verified": False,
        "helper_stopped": None,
        "helper_pipes_closed": None,
    }
    started = time.monotonic()
    parent = read_current_job()
    report["parent_job"] = parent.as_report()
    try:
        result = subprocess.run(
            [*_helper_command(10), "--read-only-job-info"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="ascii",
            close_fds=True,
            timeout=5,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        report["helper_stopped"] = report["helper_pipes_closed"] = True
        helper = JobSnapshot.from_report(result.stdout)
        report["helper_job"] = helper.as_report()
        if result.returncode != (0 if helper.failure_reason is None else 1):
            report["failure_reason"] = "helper_exit_failed"
    except subprocess.TimeoutExpired:
        # run() kills and waits for this query-only child; it is not a restoration owner.
        report["helper_stopped"] = report["helper_pipes_closed"] = True
        report["failure_reason"] = "helper_query_timeout"
    except OSError, RuntimeError:
        report["failure_reason"] = "helper_start_or_query_failed"
    except ValueError:
        report["failure_reason"] = "helper_response_invalid"
    report["diagnostic_complete"] = (
        "failure_reason" not in report
        and parent.failure_reason is None
        and report["helper_job"]["query_succeeded"]
    )
    report["elapsed_ms"] = round((time.monotonic() - started) * 1000)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--read-only-job-check", action="store_true")
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    if not args.read_only_job_check:
        parser.error("--read-only-job-check requires explicit approval for job queries")
    report_path = args.report.absolute()
    if report_path.exists() or any(
        path.is_symlink() or path.is_junction() for path in (report_path, *report_path.parents)
    ):
        parser.error("Use a new, unlinked report path; existing evidence is preserved")
    report = check()
    report_path.parent.mkdir(parents=True, exist_ok=True)
    with report_path.open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2)
    print(json.dumps(report, indent=2))
    return 0 if report["diagnostic_complete"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
