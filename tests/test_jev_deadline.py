import asyncio
import gzip
import json
import threading
from dataclasses import replace
from types import SimpleNamespace

import httpx
import pytest

from gaze_mouse.core import Rect, TargetCandidate, TargetDecision
from gaze_mouse.semantic import JevClient, JevError


def candidates():
    return [TargetCandidate("local-target", "Test", "Button", Rect(0, 0, 44, 44))]


def reply():
    return {"answers": {"target": {"choice": "c0", "confidence": 0.9}}}


def test_valid_choice_in_oversized_response_is_rejected():
    body = {**reply(), "padding": "x" * (32 * 1024)}
    client = JevClient(
        "synthetic-key", httpx.MockTransport(lambda _: httpx.Response(200, json=body))
    )
    with pytest.raises(JevError) as caught:
        client.choose(candidates(), (22, 22))
    assert caught.value.reason == "invalid_response"


def test_slow_stream_is_closed_at_deadline_without_reading_the_remaining_body(monkeypatch):
    clock = SimpleNamespace(now=0.0)
    events = []
    monkeypatch.setattr("gaze_mouse.semantic.time", SimpleNamespace(monotonic=lambda: clock.now))
    data = json.dumps(reply()).encode()

    class Stream(httpx.SyncByteStream, httpx.AsyncByteStream):
        def __iter__(self):
            for index, chunk in enumerate((data[:20], data[20:40], data[40:])):
                clock.now += 0.26
                events.append(index)
                yield chunk

        async def __aiter__(self):
            for chunk in self:
                yield chunk

        def close(self):
            events.append("closed")

        async def aclose(self):
            self.close()

    client = JevClient(
        "synthetic-key", httpx.MockTransport(lambda _: httpx.Response(200, stream=Stream()))
    )
    with pytest.raises(JevError) as caught:
        client.choose(candidates(), (22, 22))
    assert caught.value.reason == "deadline_exceeded"
    assert events == [0, 1, "closed"]


def test_excessively_nested_json_returns_sanitized_failure():
    client = JevClient(
        "synthetic-key",
        httpx.MockTransport(
            lambda _: httpx.Response(200, content=b"[" * 10000 + b"0" + b"]" * 10000)
        ),
    )
    with pytest.raises(JevError) as caught:
        client.choose(candidates(), (22, 22))
    assert str(caught.value) == "request_failed" and caught.value.reason == "invalid_response"


@pytest.mark.parametrize("stage", ["headers", "body"])
def test_total_deadline_cancels_blocked_io_and_closes_owned_transport(stage):
    events = []

    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self):
            try:
                await asyncio.Event().wait()
                yield b"unreachable"
            finally:
                events.append("body_cancelled")

        async def aclose(self):
            events.append("body_closed")

    async def respond(request):
        if stage == "headers":
            try:
                await asyncio.Event().wait()
            finally:
                events.append("headers_cancelled")
        return httpx.Response(200, stream=Stream())

    class Transport(httpx.MockTransport):
        async def aclose(self):
            events.append("transport_closed")
            await super().aclose()

    with pytest.raises(JevError) as caught:
        JevClient("synthetic-key", Transport(respond))._choose(
            candidates(), (22, 22), assistance=False, timeout=0.05
        )
    assert caught.value.reason == "deadline_exceeded"
    assert events == (
        ["headers_cancelled", "transport_closed"]
        if stage == "headers"
        else ["body_cancelled", "body_closed", "transport_closed"]
    )


def test_full_size_response_is_accepted_without_relaxing_candidate_validation():
    body = {**reply(), "padding": ""}
    body["padding"] = "x" * (32 * 1024 - len(json.dumps(body).encode()))
    raw = json.dumps(body).encode()
    client = JevClient(
        "synthetic-key", httpx.MockTransport(lambda _: httpx.Response(200, content=raw))
    )
    actual = client.choose(candidates(), (22, 22))
    assert replace(actual, timestamp=0) == TargetDecision("local-target", 0.9, 0)


def test_compressed_response_is_rejected_before_decompression():
    events = []

    class Stream(httpx.AsyncByteStream):
        async def __aiter__(self):
            events.append("read")
            yield gzip.compress(json.dumps(reply()).encode())

        async def aclose(self):
            events.append("closed")

    def respond(request):
        assert request.headers["accept-encoding"] == "identity"
        return httpx.Response(200, headers={"content-encoding": "gzip"}, stream=Stream())

    with pytest.raises(JevError) as caught:
        JevClient("synthetic-key", httpx.MockTransport(respond)).choose(candidates(), (22, 22))
    assert caught.value.reason == "invalid_response"
    assert events == ["closed"]


def test_synchronous_only_transport_hook_is_rejected_before_any_request():
    with pytest.raises(TypeError, match="transport_must_support_async_requests"):
        JevClient("synthetic-key", httpx.BaseTransport())


def test_blocked_dns_does_not_delay_daemon_worker_shutdown_or_publish_late_choice(monkeypatch):
    entered, release, finished = threading.Event(), threading.Event(), threading.Event()
    outcomes, daemon_flags = [], []

    def resolve(*args):
        daemon_flags.append(threading.current_thread().daemon)
        entered.set()
        if not release.wait(2):
            raise OSError("synthetic DNS stalled")
        return []

    async def respond(request):
        await asyncio.get_running_loop().getaddrinfo("synthetic.invalid", 443)
        return httpx.Response(200, json=reply())

    def choose():
        try:
            outcomes.append(
                JevClient("synthetic-key", httpx.MockTransport(respond))._choose(
                    candidates(), (22, 22), assistance=False, timeout=0.1
                )
            )
        except JevError as exc:
            outcomes.append(exc.reason)
        finally:
            finished.set()

    monkeypatch.setattr("gaze_mouse.semantic.socket.getaddrinfo", resolve)
    worker = threading.Thread(target=choose, daemon=True)
    worker.start()
    try:
        assert entered.wait(1)
        assert finished.wait(1), "DNS must not hold the owned worker after its deadline"
        assert outcomes == ["deadline_exceeded"] and daemon_flags == [True]
    finally:
        release.set()
        worker.join(2)
    assert outcomes == ["deadline_exceeded"]


def test_os_transport_error_is_sanitized():
    def respond(request):
        raise OSError("synthetic-key confidential transport detail")

    with pytest.raises(JevError) as caught:
        JevClient("synthetic-key", httpx.MockTransport(respond)).choose(candidates(), (22, 22))
    assert str(caught.value) == "request_failed" and caught.value.reason == "network_error"
