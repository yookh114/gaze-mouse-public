"""Opt-in AppContainer feasibility probe; never enables the application's camera.

Creates a unique per-user profile and grants RX only on a new test directory.
Removes that grant/profile afterward. Requires explicit --allow-temporary-profile.
No firewall rules, loopback exemptions, network capabilities, or installations.
"""

import argparse
import ctypes as c
import hashlib
import json
import math
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import uuid
from contextlib import ExitStack
from ctypes import wintypes as w
from enum import StrEnum
from pathlib import Path

from gaze_mouse.isolation_state import CleanupJournal, CleanupPhase
from gaze_mouse.windows_isolation import AppContainerPolicy, DeviceAccess
from gaze_mouse.windows_job import WindowsJob
from gaze_mouse.windows_process import ProcessInfo, StartupInfoEx
from gaze_mouse.windows_profile import WindowsProfile
from gaze_mouse.windows_profile import profile_environment as profile_environment


class NativeTrialMode(StrEnum):
    SYNTHETIC = "synthetic"
    LOOPBACK = "loopback"
    CAMERA = "camera"


class SecurityCapabilities(c.Structure):
    _fields_ = [
        ("sid", c.c_void_p),
        ("capabilities", c.c_void_p),
        ("count", w.DWORD),
        ("reserved", w.DWORD),
    ]


def check(result, stage):
    if not result:
        raise OSError(c.get_last_error(), stage)


class WindowsContainer(WindowsProfile):
    def __init__(self):
        super().__init__()
        # Explicit signatures preserve pointer/handle widths on Windows x64.
        signatures = [
            (self.security, "OpenProcessToken", w.BOOL, [w.HANDLE, w.DWORD, c.POINTER(w.HANDLE)]),
            (
                self.security,
                "GetTokenInformation",
                w.BOOL,
                [w.HANDLE, c.c_int, c.c_void_p, w.DWORD, c.POINTER(w.DWORD)],
            ),
            (self.kernel, "CloseHandle", w.BOOL, [w.HANDLE]),
            (
                self.kernel,
                "InitializeProcThreadAttributeList",
                w.BOOL,
                [c.c_void_p, w.DWORD, w.DWORD, c.POINTER(c.c_size_t)],
            ),
            (
                self.kernel,
                "UpdateProcThreadAttribute",
                w.BOOL,
                [c.c_void_p, w.DWORD, c.c_size_t, c.c_void_p, c.c_size_t, c.c_void_p, c.c_void_p],
            ),
            (self.kernel, "DeleteProcThreadAttributeList", None, [c.c_void_p]),
            (
                self.kernel,
                "CreateProcessW",
                w.BOOL,
                [
                    w.LPCWSTR,
                    w.LPWSTR,
                    c.c_void_p,
                    c.c_void_p,
                    w.BOOL,
                    w.DWORD,
                    c.c_void_p,
                    w.LPCWSTR,
                    c.POINTER(StartupInfoEx),
                    c.POINTER(ProcessInfo),
                ],
            ),
            (self.kernel, "ResumeThread", w.DWORD, [w.HANDLE]),
            (self.kernel, "WaitForSingleObject", w.DWORD, [w.HANDLE, w.DWORD]),
            (self.kernel, "TerminateProcess", w.BOOL, [w.HANDLE, w.UINT]),
            (self.kernel, "GetExitCodeProcess", w.BOOL, [w.HANDLE, c.POINTER(w.DWORD)]),
        ]
        for library, name, result, arguments in signatures:
            function = getattr(library, name)
            function.restype, function.argtypes = result, arguments

    def token_header(self, token, kind):
        size = w.DWORD()
        self.security.GetTokenInformation(token, kind, None, 0, c.byref(size))
        if not 4 <= size.value <= 65536:
            raise RuntimeError("invalid_token_information_size")
        buffer = c.create_string_buffer(size.value)
        check(
            self.security.GetTokenInformation(token, kind, buffer, size, c.byref(size)),
            "read_token",
        )
        return w.DWORD.from_buffer(buffer).value

    def run(
        self,
        executable,
        arguments,
        sid,
        *,
        timeout_ms=6000,
        environment=None,
        log_path=None,
        stdio=None,
        on_started=None,
        policy=None,
    ):
        if log_path is not None and stdio is not None:
            raise ValueError("conflicting_standard_handles")
        if policy is not None and (
            not isinstance(policy, AppContainerPolicy) or policy.sid != self.sid_text(sid)
        ):
            raise ValueError("probe_policy_identity_mismatch")
        self.last_child_stopped = False
        size = c.c_size_t()
        # AppContainer + job at creation; optional explicit standard handles.
        attribute_count = 3 if log_path or stdio else 2
        self.kernel.InitializeProcThreadAttributeList(None, attribute_count, 0, c.byref(size))
        if not size.value:
            raise OSError(c.get_last_error(), "attribute_size")
        attributes = c.create_string_buffer(size.value)
        check(
            self.kernel.InitializeProcThreadAttributeList(
                attributes, attribute_count, 0, c.byref(size)
            ),
            "attributes",
        )
        info = ProcessInfo()
        files = ExitStack()
        try:
            job = files.enter_context(WindowsJob())
            job.bind_startup(attributes)
            if policy is not None:
                bound = files.enter_context(policy.bind_startup(attributes, self.kernel))
            else:
                capabilities = SecurityCapabilities(sid, None, 0, 0)
                check(
                    self.kernel.UpdateProcThreadAttribute(
                        attributes,
                        0,
                        0x20009,
                        c.byref(capabilities),
                        c.sizeof(capabilities),
                        None,
                        None,
                    ),
                    "security_capabilities",
                )
            startup = StartupInfoEx()
            startup.startup.cb = c.sizeof(startup)
            startup.attributes = c.cast(attributes, c.c_void_p)
            if log_path:
                import msvcrt

                output = files.enter_context(log_path.open("wb"))
                empty = files.enter_context(open(os.devnull, "rb"))
                log_handle = msvcrt.get_osfhandle(output.fileno())
                null_handle = msvcrt.get_osfhandle(empty.fileno())
                stdio = (null_handle, log_handle, log_handle)
            if stdio is not None:
                handles = tuple(dict.fromkeys(stdio))
                for handle in handles:
                    os.set_handle_inheritable(handle, True)
                allowed_handles = (w.HANDLE * len(handles))(*handles)
                check(
                    self.kernel.UpdateProcThreadAttribute(
                        attributes,
                        0,
                        0x20002,
                        allowed_handles,
                        c.sizeof(allowed_handles),
                        None,
                        None,
                    ),
                    "explicit_log_handles",
                )
                startup.startup.flags = 0x100
                startup.startup.stdin, startup.startup.stdout, startup.startup.stderr = stdio
            command = c.create_unicode_buffer(
                subprocess.list2cmdline([str(executable), *arguments])
            )
            block = None
            flags = 0x08080004
            if environment is not None:
                block = c.create_unicode_buffer(
                    "\0".join(f"{key}={value}" for key, value in sorted(environment.items())) + "\0"
                )
                flags |= 0x400  # CREATE_UNICODE_ENVIRONMENT
            # Only explicit diagnostic handles, never the parent's other handles.
            check(
                self.kernel.CreateProcessW(
                    str(executable),
                    command,
                    None,
                    None,
                    stdio is not None,
                    flags,
                    block,
                    str(executable.parent),
                    c.byref(startup),
                    c.byref(info),
                ),
                "create_isolated_process",
            )
            # Job membership is atomic with creation, including while still suspended.
            if policy is not None:
                bound.verify(info.process)
            else:
                token = w.HANDLE()
                check(self.security.OpenProcessToken(info.process, 8, c.byref(token)), "open_token")
                try:
                    is_container = self.token_header(token, 29)
                    capability_count = self.token_header(token, 30)
                finally:
                    self.kernel.CloseHandle(token)
                if is_container != 1 or capability_count != 0:
                    raise RuntimeError("unexpected_isolation_token")
            if self.kernel.ResumeThread(info.thread) == 0xFFFFFFFF:
                raise OSError(c.get_last_error(), "resume_probe")
            if on_started is not None:
                on_started()
            if self.kernel.WaitForSingleObject(info.process, timeout_ms) != 0:
                raise RuntimeError("isolated_probe_did_not_finish")
            code = w.DWORD()
            check(self.kernel.GetExitCodeProcess(info.process, c.byref(code)), "exit_code")
            return code.value
        finally:
            try:
                if info.process and self.kernel.WaitForSingleObject(info.process, 0) != 0:
                    check(self.kernel.TerminateProcess(info.process, 1), "stop_owned_probe")
                    if self.kernel.WaitForSingleObject(info.process, 3000) != 0:
                        raise RuntimeError("owned_probe_did_not_stop")
                if info.process:
                    job.terminate()
                    job.wait_empty()
                    self.last_child_stopped = True
            finally:
                if info.thread:
                    self.kernel.CloseHandle(info.thread)
                if info.process:
                    self.kernel.CloseHandle(info.process)
                self.kernel.DeleteProcThreadAttributeList(attributes)
                files.close()


def summarize(baseline_code, isolated_code):
    return {
        "baseline_ipv4_ipv6_connected": baseline_code == 0,
        "isolated_exit_code": isolated_code,
        "loopback_access_denied": baseline_code == 0 and isolated_code == 17,
        "network_privacy_verified": False,
        "camera_capture_authorized": False,
        "camera_opened": False,
        "mediapipe_started": False,
        "firewall_changed": False,
    }


def check_timeout_cleanup(api, executable, sid):
    try:
        api.run(executable, ["--idle"], sid, timeout_ms=200)
    except RuntimeError as error:
        if str(error) != "isolated_probe_did_not_finish" or not api.last_child_stopped:
            raise
        return {"isolated_timeout_cleanup_passed": True}
    raise RuntimeError("idle_probe_unexpectedly_finished")


def validate_synthetic_report(value, *, native_sha256=None, mode=NativeTrialMode.SYNTHETIC):
    valid = (
        isinstance(value, dict)
        and value.get("mediapipe_version") == "0.10.35"
        and value.get("frames_submitted") == 30
        and value.get("frames_received") == 30
        and value.get("timestamps_match") is True
        and value.get("all_blank_frames_rejected") is True
        and value.get("camera_opened") is (mode is NativeTrialMode.CAMERA)
        and value.get("real_input_sent") is False
        and value.get("appcontainer_token_verified") is True
        and value.get("network_privacy_verified") is False
        and (
            native_sha256 is None
            or (
                value.get("native_library_sha256") == native_sha256
                and value.get("loaded_native_verified") is True
            )
        )
    )
    if not valid or mode is NativeTrialMode.SYNTHETIC:
        return valid
    from loopback_probe import denied

    checks = value.get("loopback_checks")
    if (
        not isinstance(checks, dict)
        or set(checks) != {"before_native", "native_active", "after_native"}
        or not all(denied(items) for items in checks.values())
        or value.get("loopback_access_denial_verified") is not True
    ):
        return False
    if mode is not NativeTrialMode.CAMERA:
        return True
    metrics = value.get("camera_metrics")
    if not isinstance(metrics, dict) or set(metrics) != {
        "frames_read",
        "frames_submitted",
        "callbacks",
        "tracked_callbacks",
        "resolution",
        "callback_fps",
        "callback_latency_median_ms",
    }:
        return False
    counts = [
        metrics[name]
        for name in ("frames_read", "frames_submitted", "callbacks", "tracked_callbacks")
    ]
    return (
        all(type(count) is int and 0 <= count <= 300 for count in counts)
        and 0 < counts[2] <= counts[1] <= counts[0]
        and counts[3] <= counts[2]
        and value.get("real_face_tracking_observed") is (counts[3] > 0)
        and isinstance(metrics["resolution"], list)
        and len(metrics["resolution"]) == 2
        and all(type(size) is int and 1 <= size <= 8192 for size in metrics["resolution"])
        and all(
            type(metrics[key]) in (int, float) and math.isfinite(metrics[key]) and metrics[key] >= 0
            for key in ("callback_fps", "callback_latency_median_ms")
        )
    )


def synthetic_runtime_check(
    api, sid, directory, report, *, native_sha256=None, mode=NativeTrialMode.SYNTHETIC, ports=()
):
    if native_sha256 is None and (
        report.get("public_ipv4_access_denied") is not True
        or report.get("isolation_token_checked") is not True
    ):
        raise RuntimeError("runtime_requires_prior_token_and_denial_checks")
    temporary, environment = profile_environment(api, sid)
    output = temporary / "gaze-synthetic.json"
    log = temporary / "gaze-synthetic.log"
    # The original build folder is never granted new access or executed uncontained.
    executable = directory / "runtime/GazeMouse-CameraProbe.exe"
    report["mediapipe_started"] = None  # Unknown until the child's aggregate report is validated.
    arguments = ["--report", str(output), "--profile-sid", api.sid_text(sid)]
    if native_sha256 is not None:
        arguments.extend(("--expected-native-sha256", native_sha256))
    launch = {}
    if mode is not NativeTrialMode.SYNTHETIC:
        if native_sha256 is None or len(ports) != 4:
            raise ValueError("extended_runtime_requires_pinned_native_and_loopback_ports")
        policy = AppContainerPolicy(api.sid_text(sid), device=DeviceAccess.WEBCAM)
        launch["policy"] = policy
        arguments.extend(("--isolation-device", "webcam", "--loopback-ports", *map(str, ports)))
        if mode is NativeTrialMode.CAMERA:
            arguments.extend(("--camera-check", "0"))
    try:
        code = api.run(
            executable,
            arguments,
            sid,
            timeout_ms=15000 if mode is NativeTrialMode.CAMERA else 30000,
            environment=environment,
            log_path=log,
            **launch,
        )
    finally:
        if log.is_file():
            # The synthetic-only child receives no UI names, camera images, or API keys.
            (directory / "synthetic-runtime.log").write_bytes(log.read_bytes()[-8192:])
    report["synthetic_runtime_exit_code"] = code
    report["synthetic_report_written"] = output.is_file()
    if code != 0 or not output.is_file():
        raise RuntimeError("isolated_synthetic_runtime_failed")
    try:
        value = json.loads(output.read_text(encoding="utf-8"))
    except (UnicodeError, json.JSONDecodeError) as error:
        raise RuntimeError("invalid_synthetic_runtime_report") from error
    report["synthetic_runtime_passed"] = validate_synthetic_report(
        value, native_sha256=native_sha256, mode=mode
    )
    if not report["synthetic_runtime_passed"]:
        raise RuntimeError("invalid_synthetic_runtime_report")
    report["mediapipe_started"] = True
    # Persist only allowlisted aggregate evidence before the profile is removed.
    report["synthetic_frames_received"] = value["frames_received"]
    if native_sha256 is not None:
        report.update(native_library_sha256=native_sha256, loaded_native_verified=True)
    if mode is not NativeTrialMode.SYNTHETIC:
        report.update(
            loopback_checks=value["loopback_checks"], loopback_access_denial_verified=True
        )
    if mode is NativeTrialMode.CAMERA:
        report.update(
            camera_opened=True,
            camera_metrics=value["camera_metrics"],
            real_face_tracking_observed=value["real_face_tracking_observed"],
        )


def native_synthetic_trial(source, library, opencv, *, mode=NativeTrialMode.SYNTHETIC):
    """One owned native copy; extra localhost/camera diagnostics require explicit modes."""
    from native_runtime import _sha256, inspect_candidate

    from gaze_mouse.windows_residue import WindowsResidueInspector

    if not isinstance(mode, NativeTrialMode):
        raise ValueError("invalid_native_trial_mode")

    root = Path(__file__).resolve().parents[1]
    source = source.absolute()
    if (
        source.name != "GazeMouse-CameraProbe"
        or not source.resolve().is_relative_to(root / "dist")
        or any(path.is_symlink() or path.is_junction() for path in (source, *source.parents))
        or any(path.is_symlink() or path.is_junction() for path in source.rglob("*"))
    ):
        raise ValueError("Use an unlinked CameraProbe build inside this project's dist directory")
    target = source / "_internal/mediapipe/tasks/c/libmediapipe.dll"
    if list(source.rglob("libmediapipe.dll")) != [target]:
        raise ValueError("Expected one MediaPipe DLL at the probe loader path")
    if not (source / "GazeMouse-CameraProbe.exe").is_file():
        raise ValueError("Missing CameraProbe executable")
    if _sha256(source / "_internal/models/face_landmarker.task") != (
        "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff"
    ):
        raise ValueError("probe_model_hash_mismatch")
    candidate = inspect_candidate(library, opencv)
    work = root / "work"
    work.mkdir(exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix="isolation-probe-", dir=work))
    shutil.copytree(source, directory / "runtime")
    destination = directory / "runtime" / target.relative_to(source)
    shutil.copyfile(library, destination)
    cv_destination = destination.parent / "opencv_world4120.dll"
    shutil.copyfile(opencv, cv_destination)
    if (
        _sha256(destination) != candidate["library_sha256"]
        or _sha256(cv_destination) != candidate["opencv_sha256"]
    ):
        raise RuntimeError("native_candidate_changed_while_copying")
    api = WindowsContainer()
    profile_name = "GazeMouse.Probe." + uuid.uuid4().hex
    journal = CleanupJournal(directory, profile_name)
    report = {
        "check_kind": "native-blank-frame-compatibility"
        if mode is NativeTrialMode.SYNTHETIC
        else "native-" + mode.value + "-diagnostic",
        "profile_name": profile_name,
        "profile_removed": False,
        "test_acl_removed": False,
        "child_stopped": False,
        "child_launch_attempted": False,
        "cleanup_owner_retained": False,
        "native_candidate_sha256": candidate["library_sha256"],
        "opencv_sha256": candidate["opencv_sha256"],
        "camera_capture_authorized": mode is NativeTrialMode.CAMERA,
        "camera_opened": None if mode is NativeTrialMode.CAMERA else False,
        "real_input_sent": False,
        "jev_used": False,
        "network_probe_requested": mode is not NativeTrialMode.SYNTHETIC,
        "device_access": "none" if mode is NativeTrialMode.SYNTHETIC else "webcam",
        "firewall_changed": False,
        "global_windows_settings_changed": False,
        "original_runtime_changed": False,
        "network_privacy_verified": False,
    }
    sid_string = None
    acl_tool = str(Path(os.environ["SystemRoot"]) / "System32/icacls.exe")
    try:
        journal.mark(CleanupPhase.PROFILE_CREATING)
        profile = (
            api.profile(profile_name)
            if mode is NativeTrialMode.SYNTHETIC
            else api.profile(profile_name, device=DeviceAccess.WEBCAM)
        )
        with profile as sid:
            sid_string = api.sid_text(sid)
            journal.mark(CleanupPhase.PROFILE_CREATED, sid=sid_string)
            try:
                journal.mark(CleanupPhase.ACL_GRANTING)
                subprocess.run(
                    [acl_tool, str(directory), "/grant:r", "*" + sid_string + ":(OI)(CI)(RX)"],
                    check=True,
                    timeout=10,
                    stdout=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                journal.mark(CleanupPhase.ACTIVE)
                if mode is NativeTrialMode.SYNTHETIC:
                    report["child_launch_attempted"] = True
                    synthetic_runtime_check(
                        api, sid, directory, report, native_sha256=candidate["library_sha256"]
                    )
                else:
                    from loopback_probe import listeners

                    with listeners() as ports:
                        report["loopback_baseline_verified"] = True
                        report["child_launch_attempted"] = True
                        synthetic_runtime_check(
                            api,
                            sid,
                            directory,
                            report,
                            native_sha256=candidate["library_sha256"],
                            mode=mode,
                            ports=ports,
                        )
            finally:
                report["child_stopped"] = not report["child_launch_attempted"] or getattr(
                    api, "last_child_stopped", False
                )
                try:
                    if not report["child_stopped"]:
                        raise RuntimeError("native_trial_shutdown_unconfirmed")
                    subprocess.run(
                        [acl_tool, str(directory), "/remove:g", "*" + sid_string],
                        check=True,
                        timeout=10,
                        stdout=subprocess.DEVNULL,
                        creationflags=subprocess.CREATE_NO_WINDOW,
                    )
                    report["test_acl_removed"] = True
                    journal.mark(CleanupPhase.ACL_REMOVED)
                except OSError, RuntimeError, subprocess.SubprocessError:
                    api.retain_for_review()
                    report["cleanup_owner_retained"] = True
                    raise
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        report["error"] = str(error)
    finally:
        report.update(profile_created=api.profile_created, profile_removed=api.profile_removed)
        if api.profile_removed and report["test_acl_removed"]:
            journal.mark(CleanupPhase.COMPLETE)
    if sid_string is not None:
        try:
            report["cleanup_observation"] = WindowsResidueInspector(
                Path(os.environ["LOCALAPPDATA"]) / "Packages"
            ).inspect(directory, profile_name, sid_string)
        except OSError:
            report["cleanup_observation"] = {
                "status": "unknown",
                "reason": "cleanup_observation_failed",
            }
    report["passed"] = (
        report.get("synthetic_runtime_passed") is True
        and report["child_stopped"]
        and report["profile_removed"]
        and report["test_acl_removed"]
        and report.get("cleanup_observation", {}).get("status") == "no_residue_observed"
        and "error" not in report
    )
    with (directory / "report.json").open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2)
    print(json.dumps(report, indent=2))
    print(f"Report: {directory / 'report.json'}")
    return 0 if report["passed"] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-temporary-profile", action="store_true")
    native_modes = parser.add_mutually_exclusive_group()
    native_modes.add_argument(
        "--native-runtime-only", action="store_true", help="30 blank frames; no network probes"
    )
    native_modes.add_argument(
        "--native-loopback-check",
        action="store_true",
        help="Webcam-only token, blank frames and fixed localhost probes; no capture",
    )
    native_modes.add_argument(
        "--native-camera-check",
        action="store_true",
        help="Explicit bounded isolated capture, blank frames and localhost probes",
    )
    parser.add_argument("--runtime-directory", type=Path)
    parser.add_argument("--native-library", type=Path)
    parser.add_argument("--opencv-library", type=Path)
    parser.add_argument(
        "--lifecycle-check",
        action="store_true",
        help="Time out an idle isolated helper and verify its termination; no camera",
    )
    parser.add_argument(
        "--public-tcp-check",
        action="store_true",
        help="Also compare TCP handshakes to 1.1.1.1:443; sends no application data",
    )
    parser.add_argument(
        "--synthetic-runtime-check",
        action="store_true",
        help="After successful denial check, run the copied blank-frame probe only",
    )
    parser.add_argument(
        "--synthetic-worker-check",
        action="store_true",
        help="Check the copied CameraWorker using blank images and inherited pipes only",
    )
    parser.add_argument(
        "--worker-check-mode",
        choices=("observations", "early-eof"),
        default="observations",
        help="Early EOF closes the parent input pipe immediately after isolated worker startup",
    )
    args = parser.parse_args()
    if not args.allow_temporary_profile:
        parser.error("Explicit approval and --allow-temporary-profile are required.")
    native_paths = (args.runtime_directory, args.native_library, args.opencv_library)
    if args.native_runtime_only or args.native_loopback_check or args.native_camera_check:
        if (
            not all(native_paths)
            or args.lifecycle_check
            or args.public_tcp_check
            or args.synthetic_runtime_check
            or args.synthetic_worker_check
            or args.worker_check_mode != "observations"
        ):
            parser.error("Native-only mode requires all three paths and forbids other probe modes.")
        if sys.platform != "win32":
            parser.error("Windows is required.")
        if args.native_runtime_only:
            return native_synthetic_trial(*native_paths)
        mode = NativeTrialMode.CAMERA if args.native_camera_check else NativeTrialMode.LOOPBACK
        return native_synthetic_trial(*native_paths, mode=mode)
    if any(native_paths):
        parser.error("Native paths require an explicit native trial mode.")
    if (args.synthetic_runtime_check or args.synthetic_worker_check) and not args.public_tcp_check:
        parser.error("Synthetic checks require --public-tcp-check.")
    if args.synthetic_runtime_check and args.synthetic_worker_check:
        parser.error("Choose one synthetic executable per trial.")
    if args.worker_check_mode != "observations" and not args.synthetic_worker_check:
        parser.error("--worker-check-mode requires --synthetic-worker-check.")
    if sys.platform != "win32":
        parser.error("Windows is required.")
    root = Path(__file__).resolve().parents[1]
    work = root / "work"
    work.mkdir(exist_ok=True)
    directory = Path(tempfile.mkdtemp(prefix="isolation-probe-", dir=work))
    executable = directory / "IsolationSocketProbe.exe"
    if args.synthetic_runtime_check or args.synthetic_worker_check:
        source = root / (
            "dist/GazeMouse/GazeMouse-CameraWorker"
            if args.synthetic_worker_check
            else "dist/network-probe/GazeMouse-CameraProbe"
        )
        model = (
            root / "dist/GazeMouse/_internal/models/face_landmarker.task"
            if args.synthetic_worker_check
            else source / "_internal/models/face_landmarker.task"
        )
        with model.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != (
                "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff"
            ):
                raise RuntimeError("probe_model_hash_mismatch")
        shutil.copytree(source, directory / "runtime")
        if args.synthetic_worker_check:
            target_model = directory / "runtime/_internal/models/face_landmarker.task"
            target_model.parent.mkdir(exist_ok=True)
            shutil.copy2(model, target_model)
    system = Path(os.environ["SystemRoot"])
    compiler = system / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
    subprocess.run(
        [
            str(compiler),
            "/nologo",
            "/target:exe",
            "/platform:x64",
            "/debug-",
            f"/out:{executable}",
            str(root / "scripts/IsolationSocketProbe.cs"),
        ],
        check=True,
        timeout=30,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    api = WindowsContainer()
    profile_name = "GazeMouse.Probe." + uuid.uuid4().hex
    journal = CleanupJournal(directory, profile_name)
    report = summarize(None, None)
    report.update(profile_name=profile_name, profile_removed=False, test_acl_removed=False)
    try:
        with ExitStack() as sockets:
            ports = []
            for family, address in ((socket.AF_INET, "127.0.0.1"), (socket.AF_INET6, "::1")):
                server = sockets.enter_context(socket.socket(family, socket.SOCK_STREAM))
                server.bind((address, 0))
                server.listen(4)
                ports.append(str(server.getsockname()[1]))
            baseline = subprocess.run(
                [str(executable), *ports], timeout=6, creationflags=subprocess.CREATE_NO_WINDOW
            ).returncode
            if baseline != 0:
                raise RuntimeError("baseline_loopback_failed")
            journal.mark(CleanupPhase.PROFILE_CREATING)
            with api.profile(profile_name) as sid:
                sid_string = api.sid_text(sid)
                journal.mark(CleanupPhase.PROFILE_CREATED, sid=sid_string)
                identity = "*" + sid_string
                acl_tool = str(system / "System32/icacls.exe")
                try:
                    journal.mark(CleanupPhase.ACL_GRANTING)
                    subprocess.run(
                        [acl_tool, str(directory), "/grant:r", identity + ":(OI)(CI)(RX)"],
                        check=True,
                        timeout=10,
                        stdout=subprocess.DEVNULL,
                        creationflags=subprocess.CREATE_NO_WINDOW,
                    )
                    journal.mark(CleanupPhase.ACTIVE)
                    isolated = api.run(executable, ports, sid)
                    report.update(summarize(baseline, isolated), isolation_token_checked=True)
                    if args.lifecycle_check:
                        report.update(check_timeout_cleanup(api, executable, sid))
                    if args.public_tcp_check:
                        public_baseline = subprocess.run(
                            [str(executable), "--public-ipv4"],
                            timeout=6,
                            creationflags=subprocess.CREATE_NO_WINDOW,
                        ).returncode
                        public_isolated = api.run(executable, ["--public-ipv4"], sid)
                        report.update(
                            public_ipv4_baseline_code=public_baseline,
                            public_ipv4_isolated_code=public_isolated,
                            public_ipv4_access_denied=public_baseline == 0 and public_isolated == 1,
                        )
                    if args.synthetic_runtime_check:
                        synthetic_runtime_check(api, sid, directory, report)
                    if args.synthetic_worker_check:
                        from appcontainer_worker_probe import (
                            WorkerCheckMode,
                            synthetic_worker_check,
                        )

                        synthetic_worker_check(
                            api,
                            sid,
                            directory,
                            report,
                            profile_environment,
                            mode=WorkerCheckMode(args.worker_check_mode),
                        )
                finally:
                    subprocess.run(
                        [acl_tool, str(directory), "/remove:g", identity],
                        check=True,
                        timeout=10,
                        stdout=subprocess.DEVNULL,
                        creationflags=subprocess.CREATE_NO_WINDOW,
                    )
                    report["test_acl_removed"] = True
                    journal.mark(CleanupPhase.ACL_REMOVED)
            report["profile_removed"] = True
            journal.mark(CleanupPhase.COMPLETE)
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        report["error"] = str(error)
    finally:
        report["profile_created"] = getattr(api, "profile_created", False)
        report["profile_removed"] = getattr(api, "profile_removed", False)
    report_file = directory / "report.json"
    report_file.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    print(f"Report: {report_file}")
    denied = report["loopback_access_denied"] or report.get("public_ipv4_access_denied", False)
    return (
        0
        if denied
        and report["profile_removed"]
        and report["test_acl_removed"]
        and "error" not in report
        else 1
    )


if __name__ == "__main__":
    raise SystemExit(main())
