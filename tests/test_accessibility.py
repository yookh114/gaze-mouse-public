import queue
from types import SimpleNamespace

from gaze_mouse.accessibility import AccessibilityWorker
from gaze_mouse.core import Rect


def worker_stub(*, ready, alive=True):
    worker = AccessibilityWorker.__new__(AccessibilityWorker)
    worker.ready = SimpleNamespace(is_set=lambda: ready)
    worker.process = SimpleNamespace(is_alive=lambda: alive)
    worker.requests, worker.results = queue.Queue(maxsize=1), queue.Queue(maxsize=1)
    worker.started_at = 10
    worker.pending_since = 0
    worker.generation = 0
    return worker


def test_startup_gets_separate_deadline_and_does_not_queue_queries(monkeypatch):
    worker = worker_stub(ready=False)
    monkeypatch.setattr("gaze_mouse.accessibility.time.monotonic", lambda: 12)
    assert not worker.stuck
    assert worker.request((1, 1), Rect(0, 0, 100, 100), 7) is None
    assert worker.requests.empty()
    monkeypatch.setattr("gaze_mouse.accessibility.time.monotonic", lambda: 15.1)
    assert worker.stuck


def test_query_returns_generation_and_only_one_can_be_outstanding(monkeypatch):
    worker = worker_stub(ready=True)
    monkeypatch.setattr("gaze_mouse.accessibility.time.monotonic", lambda: 12)
    bounds = Rect(0, 0, 100, 100)
    assert worker.request((1, 1), bounds, 7) == 1
    assert worker.request((2, 2), bounds, 7) is None
    assert worker.requests.get_nowait() == (1, (1, 1), bounds, 7)
    worker.results.put((1, [], 7, ""))
    assert worker.poll() == (1, [], 7, "")
    assert worker.request((2, 2), bounds, 7) == 2
    monkeypatch.setattr("gaze_mouse.accessibility.time.monotonic", lambda: 13.1)
    assert worker.stuck


def test_dead_worker_is_unavailable_without_waiting_for_request():
    assert worker_stub(ready=False, alive=False).stuck
