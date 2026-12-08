import json
import threading
from types import SimpleNamespace

import pytest

from gaze_mouse import online
from gaze_mouse.benchmark import TargetingMethod
from gaze_mouse.core import TargetDecision
from gaze_mouse.performance import PerformanceBackend, PerformanceRecorder
from gaze_mouse.semantic import JevError


@pytest.mark.parametrize("failed", [False, True])
def test_choice_job_records_only_count_latency_and_contract_outcome(monkeypatch, failed):
    clock = [10.0]
    meter = PerformanceRecorder(PerformanceBackend.PREVIEW, TargetingMethod.SEMANTIC, duration=1)
    meter.start(10)
    monkeypatch.setattr(online, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    decision = TargetDecision("private-local-id", 0.5, 10.387)

    class Client:
        def __init__(self, key):
            assert key == "private-key"

        def choose(self, candidates, gaze, *, assistance):
            assert candidates == ["private-label-1", "private-label-2"]
            clock[0] = 10.387
            if failed:
                raise JevError("network_error")
            return decision

    monkeypatch.setattr(online, "JevClient", Client)
    worker = online.OnlineWorker(performance=meter)
    assert worker.request(1, ["private-label-1", "private-label-2"], (123, 234), "private-key")
    worker.thread.join(2)
    assert not worker.thread.is_alive()
    assert worker.poll() == (1, None if failed else decision, "network_error" if failed else "")
    report = meter.report(11)
    assert report["jev_jobs_started"] == report["jev_jobs_finished"] == 1
    assert report["jev_jobs_pending_at_report"] == 0
    assert report["jev_choice_contract_successes"] == int(not failed)
    assert report["jev_job_duration"]["median_ms"] == 387
    assert report["jev_candidate_count_distribution"]["2"] == 1
    saved = json.dumps(report)
    assert not any(
        value in saved
        for value in (
            "private-key",
            "private-label-1",
            "private-label-2",
            "private-local-id",
            "123",
            "234",
        )
    )
    assert not report["release_acceptance_verified"]


def test_inflight_job_and_past_deadline_completion_remain_visible():
    meter = PerformanceRecorder(PerformanceBackend.PREVIEW, TargetingMethod.SEMANTIC, duration=1)
    meter.start(10)
    meter.jev_job_started(10.9)
    report = meter.report(11)
    assert report["jev_jobs_pending_at_report"] == 1
    assert report["jev_job_duration"]["median_ms"] is None
    meter.jev_job_finished(attempted_at=10.9, finished_at=11.5, candidate_count=8, succeeded=False)
    report = meter.report(11.6)
    assert report["jev_jobs_pending_at_report"] == 0
    assert report["jev_job_duration"]["median_ms"] == 600
    assert report["window_complete"] and not report["release_acceptance_verified"]


def test_rejected_busy_request_is_not_counted_as_a_second_jev_job(monkeypatch):
    meter = PerformanceRecorder(PerformanceBackend.PREVIEW, TargetingMethod.SEMANTIC, duration=1)
    meter.start(10)
    monkeypatch.setattr(online, "time", SimpleNamespace(monotonic=lambda: 10.1))
    entered, release = threading.Event(), threading.Event()
    decision = TargetDecision("local-id", 0.9, 10.1)

    class Client:
        def __init__(self, key):
            pass

        def choose(self, candidates, gaze, *, assistance):
            entered.set()
            assert release.wait(2)
            return decision

    monkeypatch.setattr(online, "JevClient", Client)
    worker = online.OnlineWorker(performance=meter)
    try:
        assert worker.request(1, ["label"], (0, 0), "key")
        assert entered.wait(2)
        assert not worker.request(2, ["label"], (0, 0), "key")
        assert meter.report(10.2)["jev_jobs_started"] == 1
    finally:
        release.set()
        worker.thread.join(2)
    assert not worker.thread.is_alive()
    assert worker.poll() == (1, decision, "")
    assert meter.report(11)["jev_jobs_finished"] == 1


def test_disabled_recorder_adds_no_clock_calls_or_changes_to_choice_result(monkeypatch):
    def unexpected_clock():
        pytest.fail("Disabled instrumentation must not read the clock")

    decision = TargetDecision("local-id", 0.9, 10)

    class Client:
        def __init__(self, key):
            pass

        def choose(self, candidates, gaze, *, assistance):
            return decision

    monkeypatch.setattr(online, "time", SimpleNamespace(monotonic=unexpected_clock))
    monkeypatch.setattr(online, "JevClient", Client)
    worker = online.OnlineWorker()
    assert worker.request(1, ["label"], (0, 0), "key")
    worker.thread.join(2)
    assert not worker.thread.is_alive()
    assert worker.poll() == (1, decision, "")
