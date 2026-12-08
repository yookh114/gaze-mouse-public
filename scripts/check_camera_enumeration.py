"""Compare camera metadata; optional isolated source creation never starts frame capture."""

import argparse
import json
import os
import subprocess
import time
from pathlib import Path

from check_camera_isolation import isolated_probe

from gaze_mouse.camera_worker import camera_environment
from gaze_mouse.isolation_workspace import IsolationWorkspace
from gaze_mouse.windows_isolation import DeviceAccess


def decode_count(code: int) -> dict:
    if type(code) is not int or not -(2**31) <= code < 2**32:
        raise ValueError("invalid_enumeration_code")
    if 1000 <= code <= 1064:
        return {"status": "success", "device_count": code - 1000, "native_code": None}
    native = code & 0xFFFFFFFF
    return {
        "status": "native_error" if native & 0x80000000 else "invalid_report",
        "device_count": None,
        "native_code": f"0x{native:08x}",
    }


def decode_source(code: int) -> dict:
    decoded = decode_count(code)
    if code == 2000:
        return {"status": "source_created_and_shutdown", "native_code": None}
    if code == 3000:
        return {"status": "isolation_rejected", "native_code": None}
    return {
        "status": "native_error" if decoded["status"] == "native_error" else "invalid_report",
        "native_code": f"0x{code & 0xFFFFFFFF:08x}",
    }


def check(package: Path, work: Path, *, source_check: bool = False) -> dict:
    workspace = IsolationWorkspace(package, work, device=DeviceAccess.WEBCAM)
    report = {
        "check_kind": "isolated-camera-source-and-enumeration"
        if source_check
        else "camera-enumeration-only",
        "isolated_source_check_requested": source_check,
        "frames_requested": False,
        "device_access": "webcam",
        "network_capabilities_requested": False,
        "camera_opened": None if source_check else False,
        "frames_received": 0,
        "mediapipe_inference_requested": False,
        "network_probe_requested": False,
        "network_privacy_verified": False,
        "camera_capture_authorized": False,
        "real_input_sent": False,
        "firewall_changed": False,
        "stages": {},
    }
    phase = "preparing"
    started = time.monotonic()
    try:
        with workspace.prepared() as isolation:
            phase = "compile_helper"
            executable = workspace.directory / "CameraEnumerationProbe.exe"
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
                    f"/out:{executable}",
                    str(Path(__file__).with_name("CameraEnumerationProbe.cs")),
                ],
                check=True,
                timeout=30,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            for phase in ("startup", "attributes", "enumerate"):
                arguments = ["--" + phase]
                baseline = subprocess.run(
                    [str(executable), *arguments],
                    timeout=8,
                    env=camera_environment(),
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                ).returncode
                child = isolated_probe(executable, arguments, isolation, workspace)
                report["stages"][phase] = {
                    "host": decode_count(baseline),
                    "isolated": decode_count(child),
                }
                if any(
                    result["status"] == "invalid_report"
                    for result in report["stages"][phase].values()
                ):
                    raise RuntimeError("invalid_native_enumeration_report")
            if source_check:
                phase = "isolated_source"
                report["isolated_source"] = decode_source(
                    isolated_probe(
                        executable, ["--activate-isolated"], isolation, workspace, timeout=6
                    )
                )
                if report["isolated_source"]["status"] in {"invalid_report", "isolation_rejected"}:
                    raise RuntimeError("source_check_not_verified")
    except OSError, ValueError, RuntimeError, subprocess.SubprocessError:
        report["failure_stage"] = phase
    finally:
        report["isolation_workspace"] = workspace.report
        if workspace.directory is not None:
            report["trial"] = str(workspace.directory)
    if workspace.report.get("profile_created") and not (
        workspace.report.get("profile_removed")
        and workspace.report.get("test_acl_removed")
        and workspace.report.get("cleanup_observation", {}).get("status") == "no_residue_observed"
    ):
        report["failure_stage"] = "cleanup"
    report["diagnostic_completed"] = (
        "failure_stage" not in report
        and len(report["stages"]) == 3
        and (not source_check or "isolated_source" in report)
    )
    enumeration = report["stages"].get("enumerate", {})
    host, child = enumeration.get("host", {}), enumeration.get("isolated", {})
    report["enumeration_counts_match"] = (
        host["device_count"] == child["device_count"]
        if host.get("status") == child.get("status") == "success"
        else None
    )
    report["elapsed_ms"] = round((time.monotonic() - started) * 1000)
    return report


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-temporary-profile", action="store_true")
    parser.add_argument(
        "--isolated-source-check",
        action="store_true",
        help="Requires separate human approval for isolated camera initialization; no frame capture",
    )
    parser.add_argument("--package", type=Path, default=root / "dist/GazeMouse")
    parser.add_argument("--work", type=Path, default=root / "work")
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    if not args.allow_temporary_profile:
        parser.error(
            "Explicit temporary profile approval is required; no camera approval is implied"
        )
    path = args.report.absolute()
    if path.exists() or any(
        part.is_symlink() or part.is_junction() for part in (path, *path.parents)
    ):
        parser.error("Use a new, unlinked report path")
    report = check(
        args.package.absolute(), args.work.absolute(), source_check=args.isolated_source_check
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2)
    print(json.dumps(report, indent=2))
    print(f"Report: {path}")
    return 0 if report["diagnostic_completed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
