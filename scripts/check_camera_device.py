"""Opt-in 10-second isolated camera check; saves only counts and resolution."""

import argparse
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

from gaze_mouse.camera_worker import camera_environment
from gaze_mouse.isolation_workspace import IsolationWorkspace
from gaze_mouse.windows_isolation import DeviceAccess
from gaze_mouse.windows_process import CameraLaunchCleanupError, WindowsCameraProcess


def decode_device_report(wire: bytes, *, desktop_baseline: bool = False) -> dict:
    def unique_fields(pairs):
        fields = dict(pairs)
        if len(fields) != len(pairs):
            raise ValueError("duplicate_device_report_fields")
        return fields

    if not 0 < len(wire) <= 2048:
        raise ValueError("invalid_device_report_size")
    report = json.loads(wire, object_pairs_hook=unique_fields)
    required = {
        "check_kind",
        "appcontainer_token_verified",
        "camera_opened",
        "frames_received",
        "resolution",
        "backend",
        "backends_attempted",
        "mediapipe_inference_requested",
        "network_probe_requested",
        "real_input_sent",
    }
    if (
        not isinstance(report, dict)
        or not required <= report.keys() <= required | {"failure_stage"}
        or report["check_kind"]
        != ("desktop-camera-device" if desktop_baseline else "isolated-camera-device")
        or report["appcontainer_token_verified"] is not (not desktop_baseline)
        or type(report["camera_opened"]) is not bool
        or any(
            report[key] is not False
            for key in (
                "mediapipe_inference_requested",
                "network_probe_requested",
                "real_input_sent",
            )
        )
        or type(report["frames_received"]) is not int
        or not 0 <= report["frames_received"] <= 10000
        or not isinstance(report["backends_attempted"], list)
        or len(report["backends_attempted"]) > 2
        or any(name not in ("MSMF", "DSHOW") for name in report["backends_attempted"])
        or report["backend"] not in (None, "MSMF", "DSHOW")
        or (
            "failure_stage" in report
            and (
                not isinstance(report["failure_stage"], str)
                or report["failure_stage"] not in {"cancelled", "camera_open", "camera_read"}
            )
        )
    ):
        raise ValueError("invalid_device_report")
    resolution = report["resolution"]
    if report["frames_received"]:
        if (
            report["camera_opened"] is not True
            or report["backend"] not in report["backends_attempted"]
            or not isinstance(resolution, list)
            or len(resolution) != 2
            or any(type(size) is not int or not 1 <= size <= 8192 for size in resolution)
        ):
            raise ValueError("invalid_device_resolution")
    elif resolution is not None:
        raise ValueError("unexpected_device_resolution")
    return report


# Keep native ownership if Windows cannot confirm termination; never report success.
_retained_desktop_probes = []


def check_desktop(camera: int) -> dict:
    if type(camera) is not int or not 0 <= camera <= 10:
        raise ValueError("invalid_camera")
    report = {
        "check_kind": "camera-desktop-baseline",
        "camera_check_authorized": True,
        "camera_capture_authorized": False,
        "camera_opened": None,
        "network_privacy_verified": False,
        "real_input_sent": False,
        "firewall_changed": False,
        "worker_stopped": True,
        "pipes_closed": True,
        "reader_stopped": True,
        "cleanup_owner_retained": False,
    }
    started = time.monotonic()
    deadline = started + 5
    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--desktop-child",
        "--allow-camera-check",
        "--camera",
        str(camera),
    ]
    process, reader = None, None
    replies = []
    stage = "device_launch"
    try:
        try:
            process = WindowsCameraProcess(command, camera_environment())
        except CameraLaunchCleanupError as error:
            process = error.process
            raise RuntimeError("device_launch_failed") from error

        def receive():
            try:
                wire = process.stdout.readline(2049)
                if not process.stdout.read(1):
                    replies.append(wire)
            except OSError, ValueError:
                return

        stage = "device_check"
        reader = threading.Thread(target=receive, daemon=True, name="desktop-camera-report")
        reader.start()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise subprocess.TimeoutExpired(command, 5)
        code = process.wait(timeout=remaining)
        process.terminate()
        reader.join(timeout=max(0, deadline - time.monotonic()))
        if reader.is_alive():
            raise subprocess.TimeoutExpired(command, 5)
        if code or not replies:
            raise RuntimeError("device_probe_failed")
        device = decode_device_report(replies[0], desktop_baseline=True)
        report["device"] = device
        report["camera_opened"] = device["camera_opened"]
        if "failure_stage" in device or not device["frames_received"]:
            raise RuntimeError("device_capture_unavailable")
    except subprocess.TimeoutExpired:
        report["failure_stage"] = "device_timeout"
    except OSError, ValueError, RuntimeError, subprocess.SubprocessError:
        report["failure_stage"] = stage
    finally:
        if process is not None:
            try:
                process.close()  # Closes the Job before waiting for reader/child exit.
            except OSError, RuntimeError, subprocess.SubprocessError:
                report["failure_stage"] = "device_cleanup"
            if reader is not None and reader.ident is not None:
                reader.join(timeout=0.5)
            report["worker_stopped"] = process.closed
            report["pipes_closed"] = (process.stdin is None or process.stdin.closed) and (
                process.stdout is None or process.stdout.closed
            )
            report["reader_stopped"] = reader is None or not reader.is_alive()
            if not all(report[key] for key in ("worker_stopped", "pipes_closed", "reader_stopped")):
                _retained_desktop_probes.append(process)
                report["cleanup_owner_retained"] = True
                report["failure_stage"] = "device_cleanup"
    report["elapsed_ms"] = round((time.monotonic() - started) * 1000)
    report["passed"] = "failure_stage" not in report
    return report


def check(package: Path, work: Path, camera: int) -> dict:
    workspace = IsolationWorkspace(package, work, device=DeviceAccess.WEBCAM)
    report = {
        "check_kind": "camera-device-isolation-check",
        "device_access": "webcam",
        "camera_check_authorized": True,
        "camera_capture_authorized": False,
        "camera_opened": None,
        "network_capabilities_requested": False,
        "network_privacy_verified": False,
        "real_input_sent": False,
        "firewall_changed": False,
        "worker_stopped": True,
        "pipes_closed": True,
    }
    process = None
    reader = None
    stage = "preparing"
    started = time.monotonic()
    try:
        with workspace.prepared() as isolation:
            stage = "device_launch"
            command = isolation.command(
                camera, isolation.runtime / "_internal/models/face_landmarker.task"
            )
            command += ["--device-check"]
            environment = camera_environment()
            environment.update(TEMP=str(isolation.temporary), TMP=str(isolation.temporary))
            deadline = time.monotonic() + 10
            try:
                try:
                    process = WindowsCameraProcess(command, environment, isolation=isolation.policy)
                except CameraLaunchCleanupError as error:
                    process = error.process
                    raise RuntimeError("device_launch_failed") from error
                report["parent_token_verified"] = process.isolation_verified
                if not process.isolation_verified:
                    raise RuntimeError("unverified_device_probe")
                stage = "device_check"
                try:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise subprocess.TimeoutExpired(command, 10)
                    code = process.wait(timeout=remaining)
                except subprocess.TimeoutExpired:
                    # Kill the owned Job immediately rather than extending camera time for EOF.
                    process.terminate()
                    raise
                # Descendants must not keep a camera or inherited stdout alive after exit.
                process.terminate()
                if code:
                    raise RuntimeError("device_probe_failed")
                reply = []

                def receive():
                    try:
                        wire = process.stdout.readline(2049)
                        if process.stdout.read(1):
                            return
                        reply.append(wire)
                    except OSError, ValueError:
                        return

                reader = threading.Thread(target=receive, daemon=True, name="device-check-report")
                reader.start()
                reader.join(timeout=max(0, deadline - time.monotonic()))
                if reader.is_alive():
                    raise subprocess.TimeoutExpired(command, 10)
                if not reply:
                    raise ValueError("invalid_device_report")
                wire = reply[0]
                device = decode_device_report(wire)
                report["device"] = device
                report["camera_opened"] = device["camera_opened"]
                if "failure_stage" in device or not device["frames_received"]:
                    raise RuntimeError("device_capture_unavailable")
            finally:
                if process is not None:
                    try:
                        process.close()
                    finally:
                        report["worker_stopped"] = process.closed
                        report["pipes_closed"] = (
                            process.stdin is None or process.stdin.closed
                        ) and (process.stdout is None or process.stdout.closed)
                        if reader is not None:
                            reader.join(timeout=1)
                        report["reader_stopped"] = reader is None or not reader.is_alive()
                        if not all(
                            report[key]
                            for key in ("worker_stopped", "pipes_closed", "reader_stopped")
                        ):
                            workspace.retain_for_review()
    except OSError, ValueError, RuntimeError, subprocess.SubprocessError:
        report["failure_stage"] = stage
    finally:
        report["isolation_workspace"] = workspace.report
        if workspace.directory is not None:
            report["trial"] = str(workspace.directory)
    if workspace.report.get("profile_created") and not (
        workspace.report.get("profile_removed")
        and workspace.report.get("test_acl_removed")
        and workspace.report.get("cleanup_observation", {}).get("status") == "no_residue_observed"
    ):
        report["failure_stage"] = "device_cleanup"
    report["elapsed_ms"] = round((time.monotonic() - started) * 1000)
    report["passed"] = "failure_stage" not in report
    return report


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-temporary-profile", action="store_true")
    parser.add_argument("--allow-camera-check", action="store_true")
    parser.add_argument(
        "--desktop-baseline",
        action="store_true",
        help="OpenCV-only desktop comparison, at most five seconds; no isolation changes",
    )
    parser.add_argument("--desktop-child", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--camera", type=int, choices=range(11), default=0)
    parser.add_argument("--package", type=Path, default=root / "dist/GazeMouse")
    parser.add_argument("--work", type=Path, default=root / "work")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    if not args.allow_camera_check:
        parser.error("Explicit camera approval is required")
    if args.desktop_child:
        if args.desktop_baseline or args.allow_temporary_profile or args.report:
            parser.error("Invalid desktop child arguments")
        from gaze_mouse.camera_device_check import inspect_desktop_device
        from gaze_mouse.camera_host import watch_parent

        stop = threading.Event()
        threading.Thread(target=watch_parent, args=(stop,), daemon=True).start()
        print(json.dumps(inspect_desktop_device(args.camera, stop)), flush=True)
        return 0
    if args.report is None:
        parser.error("--report is required")
    if args.desktop_baseline and args.allow_temporary_profile:
        parser.error("Desktop baseline does not use a temporary profile")
    if not args.desktop_baseline and not args.allow_temporary_profile:
        parser.error("Temporary profile approval is required for the isolated check")
    report_path = args.report.absolute()
    if report_path.exists() or any(
        path.is_symlink() or path.is_junction() for path in (report_path, *report_path.parents)
    ):
        parser.error("Use a new, unlinked report path; existing evidence is preserved")
    report = (
        check_desktop(args.camera)
        if args.desktop_baseline
        else check(args.package.absolute(), args.work.absolute(), args.camera)
    )
    report_path.parent.mkdir(parents=True, exist_ok=True)
    with report_path.open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2)
    print(json.dumps(report, indent=2))
    print(f"Report: {report_path}")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
