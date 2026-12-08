"""A single in-flight daemon job. UI enforces deadlines without waiting on HTTP."""

import queue
import threading
import time
from dataclasses import dataclass

from .performance import PerformanceRecorder
from .semantic import JevClient, JevError


@dataclass(frozen=True)
class ConnectionResult:
    elapsed_ms: float | None = None
    error: str = ""


class ConnectionTestWorker:
    """A diagnostic request never enters the target-selection or input pipeline."""

    def __init__(self):
        self.results = queue.Queue(maxsize=1)
        self.thread = None

    @property
    def busy(self):
        return self.thread is not None and self.thread.is_alive()

    def start(self, key: str) -> bool:
        if self.busy:
            return False
        self.poll()

        def run():
            try:
                result = ConnectionResult(elapsed_ms=JevClient(key).test_connection())
            except JevError as exc:
                result = ConnectionResult(error=exc.reason)
            self.results.put_nowait(result)

        self.thread = threading.Thread(target=run, daemon=True, name="jev-connection-test")
        self.thread.start()
        return True

    def poll(self):
        try:
            return self.results.get_nowait()
        except queue.Empty:
            return None


class OnlineWorker:
    def __init__(self, *, performance=None):
        if performance is not None and not isinstance(performance, PerformanceRecorder):
            raise ValueError("invalid_online_performance_recorder")
        self.performance = performance
        self.results = queue.Queue(maxsize=1)
        self.thread = None

    @property
    def busy(self):
        return self.thread is not None and self.thread.is_alive()

    def request(self, generation, candidates, gaze, key, *, assistance=False):
        if self.busy:
            return False
        # Discard a previously completed result before starting another request.
        self.poll()
        attempted_at = time.monotonic() if self.performance is not None else None
        if self.performance is not None:
            self.performance.jev_job_started(attempted_at)

        def run():
            succeeded = False
            try:
                decision = JevClient(key).choose(candidates, gaze, assistance=assistance)
                succeeded = True
                error = ""
            except JevError as exc:
                decision, error = None, str(exc)
            finally:
                if self.performance is not None:
                    self.performance.jev_job_finished(
                        attempted_at=attempted_at,
                        finished_at=time.monotonic(),
                        candidate_count=len(candidates),
                        succeeded=succeeded,
                    )
            self.results.put((generation, decision, error))

        self.thread = threading.Thread(target=run, daemon=True, name="jev-request")
        self.thread.start()
        return True

    def poll(self):
        try:
            return self.results.get_nowait()
        except queue.Empty:
            return None
