"""Opt-in read-only native recovery-guard handshake; never writes Windows settings."""

import argparse
import json
import time
from pathlib import Path

from gaze_mouse.wfp_guard import RecoveryGuard
from gaze_mouse.windows_event_collection import EventCollectionError, _EventEngine


def check() -> dict:
    report = {
        "check_kind": "wfp-recovery-readonly",
        "windows_settings_written": False,
        "camera_opened": False,
        "mediapipe_inference_requested": False,
        "network_probe_requested": False,
        "real_input_sent": False,
        "firewall_changed": False,
        "network_privacy_verified": False,
    }
    started = time.monotonic()
    stage = "read_initial_options"
    try:
        with _EventEngine() as engine:
            value, keywords = engine.read(), engine.read_keywords()
            report.update(original_value=value, original_keywords=keywords)
            guard = RecoveryGuard(timeout=10)
            report["recovery_guard"] = guard.report
            try:
                stage = "guard_handshake"
                guard.start(
                    {
                        "original_value": value,
                        "original_keywords": keywords,
                        "restore_collection": False,
                        "restore_keywords": False,
                    }
                )
                guard.ensure_active()
            finally:
                guard.close()
            stage = "read_final_options"
            final, final_keywords = engine.read(), engine.read_keywords()
            report.update(final_value=final, final_keywords=final_keywords)
            if (value, keywords) != (final, final_keywords):
                raise RuntimeError("wfp_options_changed_during_readonly_check")
    except (OSError, ValueError, RuntimeError) as error:
        report["failure_stage"] = stage
        # Only fixed reasons and the API's DWORD status: never exception text or paths.
        report["failure_reason"] = "readonly_check_failed"
        if isinstance(error, EventCollectionError):
            reason = str(error)
            if reason in (
                "event_engine_open_failed",
                "event_engine_close_failed",
                "event_collection_read_failed",
                "invalid_event_collection_value",
            ):
                report["failure_reason"] = reason
            if error.native_status is not None:
                report["native_status"] = error.native_status
    report["elapsed_ms"] = round((time.monotonic() - started) * 1000)
    report["passed"] = "failure_stage" not in report
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--read-only-native-check", action="store_true")
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    if not args.read_only_native_check:
        parser.error("--read-only-native-check requires explicit approval for administrator reads")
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
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
