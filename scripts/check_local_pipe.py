"""Opt-in local IPC probe: fixed numbers only, no restoration or Windows setting writes."""

import argparse
import json
import os
import subprocess
import sys
import time
from contextlib import ExitStack
from pathlib import Path

from gaze_mouse.windows_image_match import ImageExpectation, ImageFileMatch
from gaze_mouse.windows_local_pipe import LocalPipe, LocalPipeError, _api, new_endpoint
from gaze_mouse.windows_peer_identity import TokenPinnedProcess


def _probe_command(endpoint):
    if getattr(sys, "frozen", False) or sys.platform != "win32":
        raise LocalPipeError("pipe_probe_source_runtime_required")
    executable = Path(sys.base_prefix) / "python.exe"
    source = Path(__file__).resolve().parents[1] / "src"
    peer = Path(__file__).resolve().with_name("local_pipe_probe_peer.py")
    if not executable.is_file() or not peer.is_file():
        raise LocalPipeError("pipe_probe_runtime_unavailable")
    bootstrap = (
        "import runpy, sys; sys.path.insert(0, sys.argv.pop(1)); "
        "runpy.run_path(sys.argv.pop(1), run_name='__main__')"
    )
    return [
        str(executable),
        "-I",
        "-S",
        "-c",
        bootstrap,
        str(source),
        str(peer),
        endpoint,
        str(os.getpid()),
    ]


def _exchange(*, reject_peer, image_reference=None):
    if image_reference is not None and not isinstance(image_reference, ImageExpectation):
        raise ValueError("invalid_pipe_probe_image_reference")
    endpoint = new_endpoint()
    command = _probe_command(endpoint)
    if image_reference is not None and image_reference.path != command[0]:
        raise LocalPipeError("pipe_probe_image_reference_mismatch")
    with ExitStack() as owned:
        reference = (
            owned.enter_context(ImageFileMatch(image_reference))
            if image_reference is not None
            else None
        )
        child = None
        try:
            with LocalPipe.listen(endpoint) as server:
                child = subprocess.Popen(
                    command,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    close_fds=True,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                with TokenPinnedProcess(
                    _api().GetCurrentProcess() if reject_peer else int(child._handle)
                ) as expected:
                    if reject_peer:
                        try:
                            server.accept(expected, timeout=3)
                        except LocalPipeError as error:
                            if error.reason != "pipe_peer_mismatch":
                                raise
                        else:
                            raise LocalPipeError("pipe_probe_unexpected_peer_accepted")
                    else:
                        if reference is not None:
                            reference.verify(expected, expected.pid)
                        server.accept(expected, timeout=3)
                        if reference is not None:
                            reference.verify(expected, expected.pid)
                        if server.read(timeout=2) != b'{"probe":1}':
                            raise LocalPipeError("pipe_probe_message_mismatch")
                        server.write(b'{"probe":2}', timeout=2)
                        if server.read(timeout=2) != b'{"probe":3}':
                            raise LocalPipeError("pipe_probe_message_mismatch")
                        server.write(b'{"probe":4}', timeout=2)
            # A rejected peer needs EOF; keep the image reference held until exit.
            if child.wait(timeout=3) != (1 if reject_peer else 0):
                raise LocalPipeError("pipe_probe_peer_result_failed")
        finally:
            if child is not None:
                if child.poll() is None:
                    # Only this owned numeric-only probe, never a restoration owner.
                    child.terminate()
                    child.wait(timeout=3)
                child._handle.Close()


def check(*, image_reference=None):
    report = {
        "check_kind": "local-ipc-probe",
        "windows_settings_written": False,
        "wfp_engine_opened": False,
        "camera_opened": False,
        "mediapipe_inference_requested": False,
        "network_probe_requested": False,
        "real_input_sent": False,
        "firewall_changed": False,
        "job_policy_changed": False,
        "message_exchange_verified": False,
        "unexpected_peer_rejected": False,
        "peer_token_policy_verified": False,
        "peer_image_reference_match_verified": False,
        "source_authentication_verified": False,
        "independent_lifetime_verified": False,
        "network_privacy_verified": False,
        "recovery_ready": False,
        "cleanup_verified": False,
    }
    started = time.monotonic()
    try:
        _exchange(reject_peer=False, image_reference=image_reference)
        report["message_exchange_verified"] = True
        report["peer_token_policy_verified"] = True
        report["peer_image_reference_match_verified"] = image_reference is not None
        _exchange(reject_peer=True, image_reference=image_reference)
        report["unexpected_peer_rejected"] = True
        report["cleanup_verified"] = True
    except OSError, ValueError, RuntimeError, subprocess.SubprocessError:
        # Never serialize endpoints, PIDs, identities, paths, payloads or raw exceptions.
        report["failure_reason"] = "local_ipc_probe_failed"
    report["passed"] = "failure_reason" not in report
    report["elapsed_ms"] = round((time.monotonic() - started) * 1000)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local-ipc-check", action="store_true")
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--image-reference", type=str)
    parser.add_argument("--expected-image-sha256", type=str)
    args = parser.parse_args()
    if not args.local_ipc_check:
        parser.error("--local-ipc-check requires approval for owned local IPC probes")
    if (args.image_reference is None) != (args.expected_image_sha256 is None):
        parser.error("Image path and expected digest must be supplied together")
    try:
        reference = (
            ImageExpectation(args.image_reference, args.expected_image_sha256)
            if args.image_reference is not None
            else None
        )
    except ValueError:
        parser.error("Invalid image reference; never use a peer-supplied digest as trust")
    path = args.report.absolute()
    if path.exists() or any(p.is_symlink() or p.is_junction() for p in (path, *path.parents)):
        parser.error("Use a new, unlinked report path; existing evidence is preserved")
    report = check(image_reference=reference)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2)
    print(json.dumps(report, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
