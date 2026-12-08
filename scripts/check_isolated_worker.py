"""Opt-in product worker launch in a temporary AppContainer; blocked capture only.

No sockets, inference, camera, real input, firewall rules or loopback exemptions.
The new trial copy alone receives RX; the original package permissions are unchanged.
"""

import argparse
import json
import subprocess
import sys
import time
from enum import StrEnum
from pathlib import Path

from gaze_mouse.camera_worker import PreparedCameraIsolation, camera_environment
from gaze_mouse.isolation_workspace import IsolationWorkspace
from gaze_mouse.windows_isolation import AppContainerPolicy as AppContainerPolicy
from gaze_mouse.worker_lifecycle import check_blocked_worker


class ParentMode(StrEnum):
    SOURCE = "source"
    PACKAGED = "packaged"


def check_packaged_parent(executable: Path, isolation: PreparedCameraIsolation) -> dict:
    report_path = isolation.runtime.parent / "guard-result.json"
    subprocess.run(
        [
            str(executable),
            "--worker-guard-test",
            "--isolation-sid",
            isolation.policy.sid,
            "--isolated-runtime",
            str(isolation.runtime),
            "--isolation-temp",
            str(isolation.temporary),
            "--report",
            str(report_path),
        ],
        check=True,
        timeout=30,
        env=camera_environment(),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if report_path.is_symlink() or report_path.is_junction():
        raise RuntimeError("linked_packaged_guard_report")
    with report_path.open("rb") as stream:
        raw = stream.read(4097)
    if len(raw) > 4096:
        raise RuntimeError("invalid_packaged_guard_report")

    def unique_fields(pairs):
        result = {}
        for key, item in pairs:
            if key in result:
                raise ValueError("duplicate_guard_report_fields")
            result[key] = item
        return result

    value = json.loads(raw, object_pairs_hook=unique_fields)
    expected = {
        "check_kind": "isolated-blocked-worker-lifecycle",
        "worker_guard_available": True,
        "privacy_block_observed": True,
        "worker_stopped": True,
        "pipes_closed": True,
        "camera_capture_authorized": False,
        "network_privacy_verified": False,
        "mediapipe_inference_requested": False,
        "real_input_sent": False,
        "appcontainer_token_verified": True,
    }
    if (
        not isinstance(value, dict)
        or set(value) != set(expected)
        or any(
            type(value[key]) is not type(item) or value[key] != item
            for key, item in expected.items()
        )
    ):
        raise RuntimeError("invalid_packaged_guard_report")
    return value


def run_trial(root: Path, *, parent_mode: ParentMode = ParentMode.SOURCE) -> tuple[int, Path]:
    from gaze_mouse.tracking import CAMERA_PRIVACY_BLOCK

    if not CAMERA_PRIVACY_BLOCK:
        raise RuntimeError("isolated_trial_requires_camera_privacy_block")
    if not isinstance(parent_mode, ParentMode):
        raise ValueError("invalid_worker_parent_mode")
    package = root / "dist/GazeMouse"
    workspace = IsolationWorkspace(package, root / "work")
    report = {
        "check_kind": "isolated-blocked-worker-lifecycle",
        "parent_mode": parent_mode.value,
        "profile_created": False,
        "profile_removed": False,
        "test_acl_removed": False,
        "camera_capture_authorized": False,
        "network_privacy_verified": False,
        "camera_opened": False,
        "mediapipe_inference_requested": False,
        "network_probe_requested": False,
        "real_input_sent": False,
        "firewall_changed": False,
    }
    started = time.monotonic()
    try:
        with workspace.prepared() as isolation:
            result = (
                check_packaged_parent(package / "GazeMouse.exe", isolation)
                if parent_mode is ParentMode.PACKAGED
                else check_blocked_worker(
                    isolation.runtime / "_internal/models/face_landmarker.task",
                    timeout=20,
                    isolation=isolation,
                )
            )
            report.update(result)
    except OSError, RuntimeError, ValueError, subprocess.SubprocessError:
        if workspace.directory is None:
            raise  # Invalid packages do not create a trial or mutate Windows state.
        # Never persist arbitrary native error messages or retry outside isolation.
        report["error"] = "isolated_blocked_worker_check_failed"
        report["failure_stage"] = workspace.stage
    finally:
        if workspace.directory is not None:
            report.update(workspace.report)
            report.setdefault("cleanup_observation", {"status": "not_checked"})
            report["elapsed_ms"] = round((time.monotonic() - started) * 1000)
            report_path = workspace.directory / "report.json"
            with report_path.open("x", encoding="utf-8") as output:
                json.dump(report, output, indent=2)
    passed = (
        all(
            report.get(name) is True
            for name in (
                "worker_guard_available",
                "appcontainer_token_verified",
                "privacy_block_observed",
                "worker_stopped",
                "pipes_closed",
                "profile_created",
                "profile_removed",
                "test_acl_removed",
            )
        )
        and "error" not in report
        and report["cleanup_observation"]["status"] == "no_residue_observed"
    )
    return (0 if passed else 1), report_path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-temporary-profile", action="store_true")
    parser.add_argument("--parent-mode", choices=tuple(ParentMode), default=ParentMode.SOURCE)
    args = parser.parse_args()
    if not args.allow_temporary_profile:
        parser.error("Explicit approval and --allow-temporary-profile are required.")
    if sys.platform != "win32":
        parser.error("Windows is required.")
    code, report_path = run_trial(
        Path(__file__).resolve().parents[1], parent_mode=ParentMode(args.parent_mode)
    )
    print(report_path.read_text(encoding="utf-8"))
    print(f"Report: {report_path}")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
