import json
import threading
from types import SimpleNamespace

import httpx
import pytest

from gaze_mouse.core import Rect, TargetCandidate
from gaze_mouse.online import ConnectionResult, ConnectionTestWorker
from gaze_mouse.semantic import JevClient, JevError


def valid_response(request):
    return httpx.Response(200, json={"answers": {"target": {"choice": "c0", "confidence": 0.9}}})


def test_connection_sends_only_fixed_synthetic_data():
    requests = []

    def respond(request):
        requests.append(request)
        return valid_response(request)

    elapsed = JevClient("test-key", httpx.MockTransport(respond)).test_connection()
    assert elapsed >= 0
    assert len(requests) == 1
    request = requests[0]
    assert request.headers["authorization"] == "Bearer test-key"
    payload = json.loads(request.content)
    assert json.loads(payload["state"]) == [
        {
            "id": "c0",
            "name": "Test button A",
            "role": "Button",
            "relative_bounds": [-22, -22, 22, 22],
        },
        {
            "id": "c1",
            "name": "Test button B",
            "role": "Button",
            "relative_bounds": [38, -22, 82, 22],
        },
    ]
    assert set(payload["questions"]) == {"target"}
    assert "test-key" not in request.content.decode()


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (401, "authentication_failed"),
        (403, "authentication_failed"),
        (429, "rate_limited"),
        (500, "server_error"),
        (400, "request_rejected"),
        (302, "request_rejected"),
    ],
)
def test_connection_http_failure_does_not_expose_key_or_body(status, reason):
    client = JevClient(
        "private-key", httpx.MockTransport(lambda _: httpx.Response(status, text="private-body"))
    )
    with pytest.raises(JevError) as caught:
        client.test_connection()
    assert str(caught.value) == "request_failed"
    assert caught.value.reason == reason
    assert "private" not in repr(caught.value)


@pytest.mark.parametrize(
    ("error", "reason"),
    [(httpx.ConnectError, "network_error"), (httpx.ReadTimeout, "deadline_exceeded")],
)
def test_connection_network_failure_is_sanitized(error, reason):
    def respond(request):
        raise error("secret-key-and-url", request=request)

    with pytest.raises(JevError) as caught:
        JevClient("key", httpx.MockTransport(respond)).test_connection()
    assert caught.value.reason == reason
    assert "secret" not in str(caught.value)


@pytest.mark.parametrize(
    "body", [{}, {"answers": {"target": {"choice": "bad", "confidence": 0.9}}}]
)
def test_connection_rejects_incompatible_response(body):
    client = JevClient("key", httpx.MockTransport(lambda _: httpx.Response(200, json=body)))
    with pytest.raises(JevError) as caught:
        client.test_connection()
    assert caught.value.reason == "invalid_response"


def test_connection_without_key_never_sends_request():
    requests = []
    with pytest.raises(JevError, match="missing_key"):
        JevClient(
            "", httpx.MockTransport(lambda request: requests.append(request))
        ).test_connection()
    assert not requests


def test_diagnostic_timeout_does_not_relax_real_selection_deadline(monkeypatch):
    clock = SimpleNamespace(now=0.0)
    monkeypatch.setattr("gaze_mouse.semantic.time", SimpleNamespace(monotonic=lambda: clock.now))

    def respond(request):
        clock.now += 0.75
        return valid_response(request)

    client = JevClient("key", httpx.MockTransport(respond))
    assert client.test_connection() == 750
    with pytest.raises(JevError, match="deadline_exceeded"):
        client.choose([TargetCandidate("a", "A", "Button", Rect(0, 0, 44, 44))], (22, 22))


def test_connection_worker_is_single_flight_and_returns_only_diagnostic(monkeypatch):
    started, release = threading.Event(), threading.Event()

    class FakeClient:
        def __init__(self, key):
            assert key == "fake-key"

        def test_connection(self):
            started.set()
            assert release.wait(2)
            return 125.0

    monkeypatch.setattr("gaze_mouse.online.JevClient", FakeClient)
    worker = ConnectionTestWorker()
    try:
        assert worker.start("fake-key")
        assert started.wait(2)
        assert not worker.start("another-key")
        assert worker.poll() is None
    finally:
        release.set()
        worker.thread.join(timeout=2)
    assert not worker.busy
    assert worker.poll() == ConnectionResult(elapsed_ms=125.0)
    assert worker.poll() is None


def test_connection_worker_returns_sanitized_reason(monkeypatch):
    def check():
        raise JevError("request_failed", reason="authentication_failed")

    monkeypatch.setattr(
        "gaze_mouse.online.JevClient", lambda key: SimpleNamespace(test_connection=check)
    )
    worker = ConnectionTestWorker()
    worker.start("fake-key")
    worker.thread.join(timeout=2)
    assert worker.poll() == ConnectionResult(error="authentication_failed")
