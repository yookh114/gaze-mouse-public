"""Independent, bounded restoration owner for explicitly approved WFP diagnostics."""

import argparse
import ctypes as c
import json
import math
import queue
import subprocess
import sys
import threading
from ctypes import wintypes as w
from pathlib import Path
from typing import TextIO


class RecoveryGuardError(RuntimeError):
    """The diagnostic must not mutate settings without an armed recovery owner."""


def _reader(stream: TextIO, messages: queue.Queue, limit: int):
    try:
        while True:
            line = stream.readline(limit + 1)
            if len(line) > limit:
                messages.put_nowait("invalid\n")
                return
            messages.put(line, timeout=1)
            if not line:
                return
    except OSError, ValueError, queue.Full:
        try:
            messages.put_nowait("invalid\n")
        except queue.Full:
            pass  # A full bounded queue already wakes the owning reader.


def _timeout(seconds: float):
    if type(seconds) not in (float, int) or not math.isfinite(seconds) or not 0 < seconds <= 30:
        raise ValueError("invalid_recovery_guard_timeout")


def _verify_independent_lifetime():
    kernel = c.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.argtypes, kernel.GetCurrentProcess.restype = [], w.HANDLE
    kernel.IsProcessInJob.argtypes = [w.HANDLE, w.HANDLE, c.POINTER(w.BOOL)]
    kernel.IsProcessInJob.restype = w.BOOL
    inside_job = w.BOOL()
    if not kernel.IsProcessInJob(kernel.GetCurrentProcess(), None, c.byref(inside_job)):
        raise RecoveryGuardError("recovery_guard_job_query_failed")
    if inside_job.value:
        # Inherited job termination could kill both owners. Refuse mutations instead
        # of changing job policy or attempting to escape the caller's containment.
        raise RecoveryGuardError("recovery_guard_not_independent")


def _helper_command(timeout: float) -> list[str]:
    if getattr(sys, "frozen", False):
        raise RecoveryGuardError("recovery_guard_source_runtime_required")
    executable = (
        Path(sys.base_prefix) / "python.exe" if sys.platform == "win32" else Path(sys.executable)
    )
    source_root = Path(__file__).resolve().parent.parent
    if not executable.is_file():
        raise RecoveryGuardError("recovery_guard_runtime_unavailable")
    if not (source_root / "gaze_mouse" / "wfp_guard.py").is_file():
        raise RecoveryGuardError("recovery_guard_source_unavailable")
    # Windows venv launchers add their own job. Use the base interpreter without
    # changing inherited jobs; the child still checks its actual job membership.
    bootstrap = (
        "import runpy, sys; sys.path.insert(0, sys.argv.pop(1)); "
        "runpy.run_module('gaze_mouse.wfp_guard', run_name='__main__', alter_sys=True)"
    )
    return [
        str(executable),
        "-I",
        "-S",
        "-c",
        bootstrap,
        str(source_root),
        "--timeout",
        str(timeout),
    ]


def _snapshot(value: dict):
    if not isinstance(value, dict) or set(value) != {
        "original_value",
        "original_keywords",
        "restore_collection",
        "restore_keywords",
    }:
        raise ValueError("invalid_recovery_snapshot")
    original, keywords = value["original_value"], value["original_keywords"]
    if (
        type(original) is not int
        or original not in (0, 1)
        or type(keywords) is not int
        or not 0 <= keywords < 2**32
        or type(value["restore_collection"]) is not bool
        or type(value["restore_keywords"]) is not bool
        or value["restore_collection"]
        and original != 0
        or value["restore_keywords"]
        and keywords & 4
    ):
        raise ValueError("invalid_recovery_snapshot")


def serve(source: TextIO, output: TextIO, engine_factory, *, timeout: float = 30) -> int:
    """Never enables settings; restore only the original values supplied before writes."""
    _timeout(timeout)
    messages = queue.Queue(maxsize=2)
    thread = threading.Thread(target=_reader, args=(source, messages, 512), daemon=True)
    thread.start()
    try:
        line = messages.get(timeout=5)
        snapshot = json.loads(line)
        _snapshot(snapshot)
        with engine_factory() as engine:
            original, keywords = snapshot["original_value"], snapshot["original_keywords"]
            if engine.read() != original or engine.read_keywords() != keywords:
                raise RecoveryGuardError("recovery_snapshot_mismatch")
            try:
                output.write("ready\n")
                output.flush()
                try:
                    command = messages.get(timeout=timeout)
                except queue.Empty:
                    command = "timeout"
            finally:
                # A failed ready write/flush may follow a delivered ready message.
                # Restore on every exit after validating the original values.
                changed = False
                errors = []
                for requested, read, restore, previous in (
                    (
                        snapshot["restore_keywords"],
                        engine.read_keywords,
                        engine.set_keywords,
                        keywords,
                    ),
                    (snapshot["restore_collection"], engine.read, engine.set, original),
                ):
                    if requested:
                        try:
                            if read() != previous:
                                restore(previous)
                                changed = True
                        except OSError, RuntimeError:
                            errors.append("recovery_write_failed")
                if engine.read() != original or engine.read_keywords() != keywords or errors:
                    raise RecoveryGuardError("recovery_restore_unverified")
        output.write(
            "expired\n" if command == "timeout" else "restored\n" if changed else "verified\n"
        )
        output.flush()
        return 2 if command == "timeout" else 0 if command in ("release\n", "") else 1
    except OSError, ValueError, RuntimeError, queue.Empty:
        output.write("failed\n")
        output.flush()
        return 1


class RecoveryGuard:
    """Own only this helper, which deliberately survives this diagnostic's termination."""

    def __init__(self, *, timeout: float = 30):
        _timeout(timeout)
        self.timeout = timeout
        self.process = None
        self.thread = None
        self.messages = queue.Queue(maxsize=2)
        self.report = {
            "started": False,
            "ready": False,
            "restoration_verified": False,
            "stopped": False,
            "pipes_closed": False,
        }

    def start(self, snapshot: dict):
        _snapshot(snapshot)
        if self.process is not None:
            raise RecoveryGuardError("recovery_guard_cannot_be_restarted")
        # Do not put this process in the probe's KILL_ON_JOB_CLOSE job: it must be
        # able to restore settings if that parent disappears. It never captures data.
        self.process = subprocess.Popen(
            _helper_command(self.timeout),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="ascii",
            close_fds=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        self.report["started"] = True
        self.report["pid"] = self.process.pid
        self.thread = threading.Thread(
            target=_reader,
            args=(self.process.stdout, self.messages, 32),
            name="wfp-recovery-reader",
            daemon=True,
        )
        self.thread.start()
        self.process.stdin.write(json.dumps(snapshot) + "\n")
        self.process.stdin.flush()
        try:
            response = self.messages.get(timeout=5)
        except queue.Empty as error:
            raise RecoveryGuardError("recovery_guard_start_timeout") from error
        if response != "ready\n":
            if response == "job_bound\n":
                self.report["independent_lifetime_verified"] = False
                self.report["failure_reason"] = "job_bound"
                raise RecoveryGuardError("recovery_guard_not_independent")
            if response == "job_query_failed\n":
                self.report["independent_lifetime_verified"] = False
                self.report["failure_reason"] = "job_query_failed"
                raise RecoveryGuardError("recovery_guard_job_query_failed")
            raise RecoveryGuardError("recovery_guard_start_failed")
        self.report["independent_lifetime_verified"] = True
        self.report["ready"] = True

    def ensure_active(self):
        if not self.report["ready"] or self.process.poll() is not None:
            raise RecoveryGuardError("recovery_guard_not_active")

    def close(self):
        if self.process is None:
            return
        if self.report["stopped"] and self.report["pipes_closed"]:
            if not self.report["restoration_verified"]:
                raise RecoveryGuardError("recovery_guard_restore_unverified")
            return
        try:
            if not self.process.stdin.closed:
                try:
                    self.process.stdin.write("release\n")
                    self.process.stdin.flush()
                except OSError:
                    # EOF still requests recovery; never kill a restoration owner.
                    self.report["release_delivery_failed"] = True
                finally:
                    try:
                        self.process.stdin.close()
                    except OSError:
                        # Windows can raise again while closing a broken text pipe.
                        # Keep waiting/validating the independently running owner.
                        self.report["release_delivery_failed"] = True
            try:
                code = self.process.wait(timeout=5)
            except subprocess.TimeoutExpired as error:
                raise RecoveryGuardError("recovery_guard_shutdown_pending") from error
            self.report["stopped"] = True
            self.thread.join(timeout=1)
            replies = []
            while not self.messages.empty():
                replies.append(self.messages.get_nowait())
            self.report["restoration_verified"] = code == 0 and any(
                response in ("verified\n", "restored\n") for response in replies
            )
            if not self.report["restoration_verified"] or self.thread.is_alive():
                raise RecoveryGuardError("recovery_guard_restore_unverified")
        finally:
            if self.report["stopped"]:
                self.process.stdout.close()
                self.report["pipes_closed"] = (
                    self.process.stdin.closed and self.process.stdout.closed
                )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--timeout", type=float, default=30)
    parser.add_argument("--read-only-job-info", action="store_true")
    args = parser.parse_args()
    if args.read_only_job_info:
        from .windows_job_diagnostics import read_current_job

        snapshot = read_current_job()
        print(json.dumps(snapshot.as_report()), flush=True)
        return 0 if snapshot.failure_reason is None else 1
    from .windows_event_collection import _EventEngine

    try:
        _verify_independent_lifetime()
    except RecoveryGuardError as error:
        print(
            "job_bound" if str(error) == "recovery_guard_not_independent" else "job_query_failed",
            flush=True,
        )
        return 1
    except OSError:
        print("job_query_failed", flush=True)
        return 1
    return serve(sys.stdin, sys.stdout, _EventEngine, timeout=args.timeout)


if __name__ == "__main__":
    raise SystemExit(main())
