"""Camera-free check of the blocked worker's actual guarded launch and shutdown."""

import math
import time
from pathlib import Path

from .camera_protocol import ERRORS
from .camera_session import CameraPurpose, CameraSession, CameraState
from .camera_worker import CameraWorker, PreparedCameraIsolation
from .windows_process import WindowsCameraProcess


def check_blocked_worker(
    model: Path, *, timeout: float = 10, isolation: PreparedCameraIsolation | None = None
) -> dict:
    from .tracking import CAMERA_PRIVACY_BLOCK

    if not CAMERA_PRIVACY_BLOCK:
        raise RuntimeError("worker_guard_check_requires_camera_privacy_block")
    if type(timeout) not in (float, int) or not math.isfinite(timeout) or not 0 < timeout <= 30:
        raise ValueError("invalid_guard_check_timeout")
    worker = (
        CameraWorker(0, model, isolation=isolation)
        if isolation is not None
        else CameraWorker(0, model)
    )
    response = None
    started = time.monotonic()
    try:
        worker.start()
        deadline = started + timeout
        while time.monotonic() < deadline:
            response = worker.poll()
            if response is not None:
                break
            time.sleep(0.01)
    finally:
        worker.close()
    report = {
        "check_kind": "blocked-worker-lifecycle",
        "worker_guard_available": isinstance(worker.process, WindowsCameraProcess),
        "privacy_block_observed": response == ("error", ERRORS["privacy_blocked"]),
        "worker_stopped": not worker.is_alive(),
        "pipes_closed": bool(
            worker.process and worker.process.stdin.closed and worker.process.stdout.closed
        ),
        "camera_capture_authorized": False,
        "network_privacy_verified": False,
        "mediapipe_inference_requested": False,
        "real_input_sent": False,
    }
    if isolation is not None:
        report["check_kind"] = "isolated-blocked-worker-lifecycle"
        report["appcontainer_token_verified"] = bool(
            isinstance(worker.process, WindowsCameraProcess) and worker.process.isolation_verified
        )
        if not report["appcontainer_token_verified"]:
            raise RuntimeError("blocked_worker_isolation_check_failed")
    if not all(
        report[name]
        for name in (
            "worker_guard_available",
            "privacy_block_observed",
            "worker_stopped",
            "pipes_closed",
        )
    ):
        raise RuntimeError("blocked_worker_guard_check_failed")
    return report


def check_blocked_session(package: Path, work: Path, *, timeout: float = 30) -> dict:
    """Explicitly authorized profile/ACL check; never usable after capture is enabled."""
    from .tracking import CAMERA_PRIVACY_BLOCK

    if not CAMERA_PRIVACY_BLOCK:
        raise RuntimeError("session_check_requires_camera_privacy_block")
    if type(timeout) not in (int, float) or not math.isfinite(timeout) or not 0 < timeout <= 30:
        raise ValueError("invalid_session_check_timeout")
    session = CameraSession(0, package, work, purpose=CameraPurpose.BLOCKED_CHECK)
    try:
        session.start()
        if not session.wait(timeout):
            session.close()
            if not session.wait(20):
                raise RuntimeError("blocked_session_cleanup_pending")
            raise RuntimeError("blocked_session_check_timed_out")
    finally:
        session.close()
    report = session.diagnostics()
    if (
        session.state is not CameraState.CLOSED
        or not all(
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
        or report.get("cleanup_observation", {}).get("status") != "no_residue_observed"
    ):
        raise RuntimeError("blocked_session_lifecycle_check_failed")
    return {
        **report,
        "check_kind": "isolated-blocked-session-lifecycle",
        "camera_capture_authorized": False,
        "camera_opened": False,
        "mediapipe_inference_requested": False,
        "network_probe_requested": False,
        "real_input_sent": False,
        "firewall_changed": False,
    }
