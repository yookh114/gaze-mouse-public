"""Camera process owner. Frozen builds use a distinct executable, never the Jev host."""

import os
import queue
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from .camera_network_policy_design import (
    PolicyLifetime,
    PreparationState,
    TemporaryPolicyPreparation,
)
from .camera_preview import MAX_PREVIEW_MESSAGE_BYTES, CameraPreviewFrame, decode_camera_message
from .camera_protocol import ERRORS, MAX_MESSAGE_BYTES, PREVIEW_ACK, PREVIEW_REQUEST
from .core import FrameObservation
from .performance import PerformanceRecorder
from .windows_bfe_monitor import WindowsBfeMonitor
from .windows_camera_policy import WindowsCameraPolicy
from .windows_isolation import AppContainerPolicy, DeviceAccess, IsolationError
from .windows_process import CameraLaunchCleanupError, CameraLaunchMode, WindowsCameraProcess


@dataclass(frozen=True)
class PreparedCameraIsolation:
    """An explicitly prepared copied runtime and profile temp; no system mutations here."""

    runtime: Path
    temporary: Path
    policy: AppContainerPolicy

    def __post_init__(self):
        if not isinstance(self.policy, AppContainerPolicy):
            raise ValueError("invalid_camera_isolation_policy")
        for path in (self.runtime, self.temporary):
            if (
                not isinstance(path, Path)
                or not path.is_absolute()
                or not path.is_dir()
                or path.is_symlink()
                or path.is_junction()
            ):
                raise ValueError("invalid_prepared_camera_directory")

    def command(self, camera: int, model: Path) -> list[str]:
        if self.runtime.is_symlink() or self.runtime.is_junction():
            raise ValueError("linked_isolated_camera_runtime")
        executable = self.runtime / "GazeMouse-CameraWorker.exe"
        expected_model = self.runtime / "_internal/models/face_landmarker.task"
        if model.resolve() != expected_model.resolve():
            raise ValueError("isolated_model_outside_runtime")
        for path in (executable, expected_model):
            if not path.is_file():
                raise ValueError("missing_isolated_camera_runtime")
            current = path
            while current != self.runtime:
                if current.is_symlink() or current.is_junction():
                    raise ValueError("linked_isolated_camera_runtime")
                current = current.parent
        return [
            str(executable),
            "--camera",
            str(camera),
            "--model",
            str(expected_model),
            "--profile-sid",
            self.policy.sid,
            "--isolation-device",
            self.policy.device.value,
        ]


def camera_environment() -> dict[str, str]:
    """Runtime paths only; do not inherit API keys, proxies, or Python injection settings."""
    source = {key.upper(): value for key, value in os.environ.items()}
    system = source.get("SYSTEMROOT", "")
    if not system or not Path(system).is_absolute():
        raise OSError("camera_system_root_missing")
    paths = [Path(system) / "System32", Path(system)]
    if not getattr(sys, "frozen", False):
        paths = [Path(sys.executable).parent, Path(sys.base_prefix), *paths]
    result = {
        "SystemRoot": system,
        "WINDIR": system,
        "PATH": os.pathsep.join(map(str, paths)),
        "PYTHONNOUSERSITE": "1",
        "PYTHONUTF8": "1",
        "PYINSTALLER_RESET_ENVIRONMENT": "1",
    }
    for key in ("TEMP", "TMP", "USERPROFILE", "LOCALAPPDATA", "APPDATA"):
        if source.get(key):
            result[key] = source[key]
    return result


def worker_command(
    camera: int,
    model: Path,
    *,
    synthetic: bool = False,
    isolation: PreparedCameraIsolation | None = None,
    preview: bool = False,
) -> list[str]:
    if type(camera) is not int or not 0 <= camera <= 10:
        raise ValueError("invalid_camera")
    if type(synthetic) is not bool:
        raise ValueError("invalid_synthetic_mode")
    if type(preview) is not bool or (preview and synthetic):
        raise ValueError("invalid_local_preview_mode")
    if isolation is not None:
        if not isinstance(isolation, PreparedCameraIsolation):
            raise ValueError("invalid_prepared_camera_isolation")
        command = isolation.command(camera, model)
        if synthetic:
            command.append("--synthetic")
        if preview:
            command.append("--preview-on-request")
        return command
    if getattr(sys, "frozen", False):
        executable = (
            Path(sys.executable).parent / "GazeMouse-CameraWorker/GazeMouse-CameraWorker.exe"
        )
        command = [str(executable)]
    else:
        command = [sys.executable, "-m", "gaze_mouse.camera_host"]
    command += ["--camera", str(camera), "--model", str(model.resolve())]
    if synthetic:
        command.append("--synthetic")
    if preview:
        command.append("--preview-on-request")
    return command


class CameraWorker:
    def __init__(
        self,
        camera: int,
        model: Path,
        *,
        synthetic: bool = False,
        isolation: PreparedCameraIsolation | None = None,
        performance: PerformanceRecorder | None = None,
        preview: bool = False,
    ):
        if performance is not None and (
            not isinstance(performance, PerformanceRecorder) or synthetic
        ):
            raise ValueError("invalid_camera_performance_recorder")
        self.performance = performance
        self._performance_stream = object()
        self.command = worker_command(
            camera, model, synthetic=synthetic, isolation=isolation, preview=preview
        )
        self.preview_enabled = preview
        self._preview_lock = threading.Lock()
        self._preview: CameraPreviewFrame | None = None
        self._preview_pending = False
        self._last_preview_timestamp = -1.0
        self.isolation = isolation
        self.synthetic = synthetic
        self.process = None
        self.mailbox = queue.Queue(maxsize=3 if synthetic else 1)
        self.reader = None
        self.closing = threading.Event()
        self.failure = None
        self.last_timestamp = -1.0
        self.last_received_at = None
        self.started_at = None
        self._policy_preparation: TemporaryPolicyPreparation | None = None
        self._service_monitor: WindowsBfeMonitor | None = None
        self._policy_lock = threading.RLock()

    def _launch_process(self, mode: CameraLaunchMode = CameraLaunchMode.AUTOMATIC) -> bool:
        if self.process is not None or self.closing.is_set():
            raise RuntimeError("Camera worker cannot be restarted")
        try:
            if sys.platform == "win32":
                environment = camera_environment()
                if self.isolation is None:
                    self.process = WindowsCameraProcess(self.command, environment)
                else:
                    environment.update(
                        TEMP=str(self.isolation.temporary), TMP=str(self.isolation.temporary)
                    )
                    if mode is CameraLaunchMode.SUSPENDED:
                        self.process = WindowsCameraProcess(
                            self.command,
                            environment,
                            isolation=self.isolation.policy,
                            launch_mode=mode,
                        )
                    else:
                        self.process = WindowsCameraProcess(
                            self.command, environment, isolation=self.isolation.policy
                        )
            else:
                if self.isolation is not None:
                    raise IsolationError("AppContainer requires Windows")
                self.process = subprocess.Popen(
                    self.command,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    shell=False,
                    close_fds=True,
                )
        except CameraLaunchCleanupError as error:
            self.process = error.process
            self.failure = ERRORS[
                "isolation_failed" if self.isolation is not None else "lifetime_guard_failed"
            ]
            return False
        except FileNotFoundError, NotADirectoryError:
            self.failure = ERRORS["worker_missing"]
            return False
        except OSError, RuntimeError, ValueError:
            self.failure = ERRORS[
                "isolation_failed" if self.isolation is not None else "lifetime_guard_failed"
            ]
            return False
        return True

    def start(self):
        with self._policy_lock:
            if self._policy_preparation is not None:
                raise RuntimeError("policy_preparation_cannot_start_capture")
            if not self._launch_process():
                return
            try:
                self._start_reader()
            except RuntimeError:
                self.failure = ERRORS["lifetime_guard_failed"]
                self.close()

    def _start_reader(self) -> None:
        self.reader = threading.Thread(target=self._read, daemon=True, name="camera-ipc")
        self.started_at = time.monotonic()
        try:
            self.reader.start()
        except RuntimeError:
            self.reader = None
            raise

    def prepare_policy(
        self, engine: WindowsCameraPolicy, *, service_monitor: WindowsBfeMonitor | None = None
    ) -> None:
        """Connect policy/worker ownership without resume or an IPC reader.

        Not a GUI activation entry point: the native factory and capture gate
        remain blocked. The injected engine path is exercised by mock tests.
        """
        with self._policy_lock:
            if (
                sys.platform != "win32"
                or self.isolation is None
                or not isinstance(engine, WindowsCameraPolicy)
            ):
                raise ValueError("camera_policy_preparation_requires_windows_isolation")
            if (
                self.process is not None
                or self.closing.is_set()
                or self._policy_preparation is not None
            ):
                raise RuntimeError("Camera worker cannot be restarted")
            engine.validate_preparation(self.isolation.policy)
            if service_monitor is not None:
                if not isinstance(service_monitor, WindowsBfeMonitor):
                    raise ValueError("invalid_camera_service_monitor")
                service_monitor.check()
                self._service_monitor = service_monitor
            self._policy_preparation = TemporaryPolicyPreparation(
                self.isolation.policy,
                engine,
                self,
                lifetime=PolicyLifetime.NONPERSISTENT,
            )
            if not self._launch_process(CameraLaunchMode.SUSPENDED):
                self.close()
                return
            try:
                self._policy_preparation.prepare()
            except BaseException as failure:
                self.failure = ERRORS["isolation_failed"]
                if self._policy_preparation.state is PreparationState.FAILED:
                    self.closing.set()
                    self.failure = ERRORS["isolation_cleanup_failed"]
                    raise
                try:
                    self.close()
                except BaseException as cleanup_failure:
                    raise BaseExceptionGroup(
                        "camera_worker_policy_preparation_and_cleanup_failed",
                        [failure, cleanup_failure],
                    ) from None
                raise

    def verify_suspended(self, profile: AppContainerPolicy) -> None:
        if (
            self.closing.is_set()
            or self.isolation is None
            or self.isolation.policy != profile
            or not isinstance(self.process, WindowsCameraProcess)
        ):
            raise RuntimeError("camera_policy_worker_identity_unconfirmed")
        if self._service_monitor is not None:
            self._service_monitor.check()
        self.process.verify_suspended(profile)
        if self._service_monitor is not None:
            self._service_monitor.check()

    def activate_policy(self) -> None:
        """Wire production startup without bypassing either independent release gate."""
        from . import windows_camera_policy
        from .tracking import CAMERA_PRIVACY_BLOCK

        with self._policy_lock:
            if CAMERA_PRIVACY_BLOCK or windows_camera_policy.NATIVE_POLICY_ACTIVATION_BLOCK:
                raise RuntimeError("camera_policy_capture_blocked")
            if (
                self._policy_preparation is None
                or self._policy_preparation.state is not PreparationState.PREPARED
                or self.closing.is_set()
                or self.failure
                or self.synthetic
                or self.isolation is None
                or self.isolation.policy.device is not DeviceAccess.WEBCAM
                or self._service_monitor is None
            ):
                raise RuntimeError("camera_policy_activation_not_ready")
            try:
                self._policy_preparation.activate()
                self._start_reader()
            except BaseException as failure:
                self.failure = ERRORS["isolation_failed"]
                # activate already attempted teardown on failure. Do not retry
                # an uncertain stop/deletion automatically from this outer owner.
                if self._policy_preparation.state is PreparationState.FAILED:
                    self.closing.set()
                    self.failure = ERRORS["isolation_cleanup_failed"]
                    raise
                try:
                    self.close()
                except BaseException as cleanup_failure:
                    raise BaseExceptionGroup(
                        "camera_worker_activation_and_cleanup_failed", [failure, cleanup_failure]
                    ) from None
                raise

    def resume_after_policy(self, profile: AppContainerPolicy) -> None:
        if (
            self._policy_preparation is None
            or self._policy_preparation.state is not PreparationState.ACTIVATING
        ):
            raise RuntimeError("camera_policy_resume_not_authorized")
        self.verify_suspended(profile)
        self.process.resume_after_policy(profile)

    def verify_running(self, profile: AppContainerPolicy) -> None:
        if (
            self.closing.is_set()
            or self.isolation is None
            or self.isolation.policy != profile
            or not isinstance(self.process, WindowsCameraProcess)
        ):
            raise RuntimeError("camera_policy_worker_identity_unconfirmed")
        if self._service_monitor is not None:
            self._service_monitor.check()
        self.process.verify_running(profile)
        if self._service_monitor is not None:
            self._service_monitor.check()

    def stop_and_wait(self) -> None:
        if self.process is None:
            return  # Launch never acquired an owner; there is no child to stop.
        if not isinstance(self.process, WindowsCameraProcess):
            raise RuntimeError("camera_policy_worker_lifetime_unconfirmed")
        self.process.stop_and_wait()

    def policy_report(self) -> dict:
        with self._policy_lock:
            if self._policy_preparation is None:
                raise RuntimeError("camera_policy_not_prepared")
            report = self._policy_preparation.report()
            report["cleanup_owner_retained"] = bool(
                report["session_retained"]
                or (self.process is not None and not self.process.closed)
                or (self.reader is not None and self.reader.is_alive())
            )
            return report

    def _read(self):
        try:
            while not self.closing.is_set():
                limit = MAX_PREVIEW_MESSAGE_BYTES if self.preview_enabled else MAX_MESSAGE_BYTES
                line = self.process.stdout.readline(limit + 1)
                if not line:
                    if not self.closing.is_set():
                        self.failure = self.failure or ERRORS["camera_failed"]
                    break
                if line == PREVIEW_ACK:
                    with self._preview_lock:
                        if not self._preview_pending:
                            raise ValueError("unsolicited_preview_ack")
                        self._preview_pending = False
                    continue
                kind, value = decode_camera_message(line, allow_preview=self.preview_enabled)
                if kind == "preview":
                    if value.timestamp <= self._last_preview_timestamp:
                        raise ValueError("non_monotonic_preview")
                    self._last_preview_timestamp = value.timestamp
                    with self._preview_lock:
                        if not self._preview_pending:
                            raise ValueError("unsolicited_preview_frame")
                        if (
                            not self.closing.is_set()
                            and 0 <= time.monotonic() - value.timestamp <= 1
                        ):
                            self._preview = value
                    continue  # Video cannot refresh gaze timestamps, heartbeat or performance counters.
                if kind == "error":
                    self.failure = value
                    break
                if value.timestamp <= self.last_timestamp:
                    raise ValueError("non_monotonic_sample")
                self.last_timestamp = value.timestamp
                received = time.monotonic()
                self.last_received_at = received
                if self.synthetic and (
                    value.confidence
                    or value.features
                    or not -0.05 <= received - value.timestamp <= 0.25
                ):
                    raise ValueError("invalid_synthetic_observation")
                if self.performance is not None:
                    self.performance.camera_observation(
                        value.timestamp,
                        received,
                        usable=value.confidence >= 0.6 and 0 <= received - value.timestamp <= 0.25,
                        pipeline=value.pipeline,
                        stream=self._performance_stream,
                    )
                if not -0.05 <= received - value.timestamp <= 0.25:
                    value = FrameObservation(received, 0)
                if not self.synthetic:
                    try:
                        self.mailbox.get_nowait()
                    except queue.Empty:
                        pass
                self.mailbox.put_nowait((kind, value))
        except ValueError, TypeError, UnicodeError, OSError, RecursionError, queue.Full:
            if not self.closing.is_set():
                self.failure = self.failure or ERRORS["protocol_failed"]
        finally:
            if self.failure:
                try:
                    if self.process.poll() is None:
                        self.process.terminate()
                except OSError, RuntimeError:
                    # The UI still sees the failure and closes the owned job. Never resume input.
                    self.failure = ERRORS["lifetime_guard_failed"]

    def poll_preview(self) -> CameraPreviewFrame | None:
        with self._preview_lock:
            frame, self._preview = self._preview, None
        if self.closing.is_set() or self.failure or frame is None:
            return None
        return frame if 0 <= time.monotonic() - frame.timestamp <= 1 else None

    def poll(self):
        if self._policy_preparation is not None:
            with self._policy_lock:
                if not self.failure and not self.closing.is_set():
                    try:
                        self._policy_preparation.check_health()
                    except OSError, RuntimeError, ValueError, ExceptionGroup:
                        self.closing.set()
                        if self._policy_preparation.state is PreparationState.CLOSED:
                            self.failure = ERRORS["isolation_failed"]
                            try:
                                self.close()
                            except OSError, RuntimeError, ValueError, ExceptionGroup:
                                self.failure = ERRORS["isolation_cleanup_failed"]
                        else:
                            # check_health already attempted safe cleanup. Keep
                            # uncertain owners for an explicit close retry.
                            self.failure = ERRORS["isolation_cleanup_failed"]
                if self.failure:
                    return "error", self.failure
                if (
                    self._policy_preparation.state is not PreparationState.ACTIVE
                    or self.closing.is_set()
                ):
                    return None  # Inert preparation never publishes camera observations.
        # Errors take precedence over a previously queued valid observation.
        now = time.monotonic()
        if (
            self.started_at is not None
            and self.last_timestamp < 0
            and now - self.started_at >= 10
            and self.is_alive()
        ):
            self.failure = ERRORS["startup_timeout"]
            self.process.terminate()
        elif (
            self.last_received_at is not None
            and now - self.last_received_at >= 1
            and self.is_alive()
        ):
            self.failure = ERRORS["stream_timeout"]
            self.process.terminate()
        if self.failure:
            return "error", self.failure
        if self.closing.is_set():
            return None
        if self.process is not None and not self.is_alive() and not self.closing.is_set():
            return "error", ERRORS["camera_failed"]
        try:
            kind, value = self.mailbox.get_nowait()
            if not 0 <= now - value.timestamp < 0.25:
                value = FrameObservation(now, 0)
            if self.closing.is_set():
                return None
            return kind, value
        except queue.Empty:
            return None

    def request_preview(self) -> None:
        if not self.preview_enabled:
            return
        with self._preview_lock:
            if (
                self._preview_pending
                or self.closing.is_set()
                or self.failure
                or self.last_received_at is None
                or not self.is_alive()
            ):
                return
            self._preview_pending = True
            try:
                # At most one byte can be outstanding. The child replies even
                # when encoding produces no image, and EOF remains the stop signal.
                if self.process.stdin.write(PREVIEW_REQUEST) != len(PREVIEW_REQUEST):
                    raise OSError("preview_request_write_incomplete")
                self.process.stdin.flush()
            except OSError, ValueError:
                if not self.closing.is_set():
                    self.failure = ERRORS["protocol_failed"]

    def is_alive(self):
        return self.process is not None and self.process.poll() is None

    def close(self):
        self.closing.set()
        with self._preview_lock:
            self._preview = None
        if self._policy_preparation is not None:
            with self._policy_lock:
                try:
                    # Whole Job quiescence precedes WFP removal. Failure retains
                    # the Job/thread/pipes and policy owner for explicit retry.
                    self._policy_preparation.close()
                    if self.process is not None:
                        self.process.close()
                    if self.reader:
                        self.reader.join(timeout=1)
                        if self.reader.is_alive():
                            raise RuntimeError("camera_policy_reader_stop_unconfirmed")
                except BaseException:
                    self.failure = ERRORS["isolation_cleanup_failed"]
                    raise
            return
        if self.process is None:
            return
        pipe_error = None
        try:
            if self.process.stdin and not self.process.stdin.closed:
                try:
                    self.process.stdin.close()  # EOF requests graceful shutdown in the child.
                except OSError as error:
                    # A broken control pipe must not skip the owned Job's cleanup.
                    pipe_error = error
                    self.failure = ERRORS["lifetime_guard_failed"]
            if not isinstance(self.process, WindowsCameraProcess) or not self.process.closed:
                try:
                    self.process.wait(timeout=0.5)
                except subprocess.TimeoutExpired:
                    self.process.terminate()
                    self.process.wait(timeout=1)
        finally:
            # A failed exit-code query must not skip closing the lifetime guard.
            if isinstance(self.process, WindowsCameraProcess):
                self.process.close()
            if self.reader:
                self.reader.join(timeout=1)
            if self.process.stdout:
                self.process.stdout.close()
        if pipe_error is not None:
            raise OSError("camera_control_pipe_close_failed") from pipe_error
