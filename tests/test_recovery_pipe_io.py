"""Numeric fixtures only, including native local duplex I/O; never actual WFP."""

import json
import os
import threading
from contextlib import contextmanager

import pytest

from gaze_mouse import recovery_pipe_io as protocol
from gaze_mouse import wfp_guard
from gaze_mouse import windows_event_collection as collection
from gaze_mouse import windows_local_pipe as pipe

SNAPSHOT = {
    "original_value": 0,
    "original_keywords": 3,
    "restore_collection": True,
    "restore_keywords": True,
}


@pytest.fixture(autouse=True)
def forbid_native_settings(monkeypatch):
    monkeypatch.setattr(
        collection, "_EventEngine", lambda: pytest.fail("Only numeric settings fixtures")
    )


class ChannelModel:
    def __init__(self, message=b"release\n", *, failure=None, close_failure=False):
        self.message, self.failure, self.close_failure = message, failure, close_failure
        self.events = []

    def read(self, **kwargs):
        self.events.append("read")
        if self.failure:
            raise self.failure
        return self.message

    def write(self, value, **kwargs):
        self.events.append(("write", value))
        if self.failure:
            raise self.failure

    def request_stop(self):
        self.events.append("stop")

    def close(self):
        self.events.append("close")
        if self.close_failure:
            raise pipe.PipeCleanupPending(self)


def model(monkeypatch, reader=None, writer=None, *, duplicate_fault=False):
    original = pipe.LocalPipe.__new__(pipe.LocalPipe)
    original.request_stop = lambda: events.append("stop")
    original.close = lambda: events.append("close")
    events = []
    reader, writer = reader or ChannelModel(), writer or ChannelModel()

    def duplicate(direction):
        if direction is pipe.PipeDirection.READ:
            return reader
        if duplicate_fault:
            raise pipe.LocalPipeError("pipe_duplicate_failed")
        return writer

    original.duplicate = duplicate
    return protocol.RecoveryPipeIO(original, timeout=1), (events, reader, writer)


@pytest.mark.parametrize(
    "value", [b"", b"no newline", b"\n", b"a\nb\n", b"a\r\n", b"\x00\n", b"\xff\n", b"\x01\n"]
)
def test_invalid_incoming_message_is_not_truncated_or_forwarded(monkeypatch, value):
    with model(monkeypatch, ChannelModel(value))[0] as connection:
        with pytest.raises(ValueError, match="invalid_recovery_pipe_line"):
            connection.reader.readline(513)


@pytest.mark.parametrize(
    "value", ["", "ready", "\n", "a\nb\n", "a\r\n", "암호\n", "x" * 512 + "\n"]
)
def test_invalid_outgoing_line_never_calls_native_write(monkeypatch, value):
    connection, (_, _, writer) = model(monkeypatch)
    with connection:
        with pytest.raises(ValueError, match="line"):
            connection.writer.write(value)
        assert writer.events == []


def test_limit_failure_does_not_hide_extra_message_content(monkeypatch):
    connection, _ = model(monkeypatch, ChannelModel(b"release\n"))
    with connection:
        with pytest.raises(ValueError, match="too_long"):
            connection.reader.readline(3)
        assert connection.reader.readline(8) == "release\n"


def test_maximum_line_is_preserved_exactly_in_both_directions(monkeypatch):
    line = "x" * (pipe.MAX_MESSAGE - 1) + "\n"
    connection, (_, _, writer) = model(monkeypatch, ChannelModel(line.encode("ascii")))
    with connection:
        assert connection.reader.readline(pipe.MAX_MESSAGE) == line
        assert connection.writer.write(line) == pipe.MAX_MESSAGE
        connection.writer.flush()
        assert writer.events == [("write", line.encode("ascii"))]


@pytest.mark.parametrize("status", [109, 232, 233, 5, 995, None])
def test_read_disconnect_is_eof_but_other_errors_reach_existing_reader(monkeypatch, status):
    connection, _ = model(
        monkeypatch,
        ChannelModel(failure=pipe.LocalPipeError("pipe_io_failed", native_status=status)),
    )
    with connection:
        if status in (109, 232, 233):
            assert connection.reader.readline() == ""
        else:
            with pytest.raises(OSError, match="read_failed"):
                connection.reader.readline()


def test_write_failure_is_not_a_successful_flush_or_reply(monkeypatch):
    connection, _ = model(
        monkeypatch, writer=ChannelModel(failure=pipe.LocalPipeError("pipe_io_failed"))
    )
    with connection:
        with pytest.raises(OSError, match="write_failed"):
            connection.writer.write("ready\n")


def test_close_attempts_every_owned_handle_and_allows_explicit_cleanup_retry(monkeypatch):
    connection, (original, reader, writer) = model(
        monkeypatch, reader=ChannelModel(close_failure=True)
    )
    with pytest.raises(pipe.PipeCleanupPending) as error:
        connection.close()
    assert error.value.owner is reader
    assert original == reader.events == writer.events == ["stop", "close"]
    with pytest.raises(OSError, match="closed"):
        connection.reader.readline()
    with pytest.raises(OSError, match="closed"):
        connection.writer.write("release\n")
    reader.close_failure = False
    connection.close()
    assert reader.events == ["stop", "close", "stop", "close"]


def test_partial_duplicate_failure_closes_original_and_successful_copy():
    original = pipe.LocalPipe.__new__(pipe.LocalPipe)
    reader = ChannelModel()
    events = []
    original.request_stop = lambda: events.append("stop")
    original.close = lambda: events.append("close")

    def duplicate(direction):
        if direction is pipe.PipeDirection.READ:
            return reader
        raise pipe.LocalPipeError("pipe_duplicate_failed")

    original.duplicate = duplicate
    with pytest.raises(pipe.LocalPipeError, match="duplicate_failed"):
        protocol.RecoveryPipeIO(original)
    assert reader.events == events == ["stop", "close"]


@contextmanager
def native_pair():
    kernel, name = pipe._api(), pipe.new_endpoint()
    with pipe.ProcessPin(kernel.GetCurrentProcess()) as process:
        with pipe.LocalPipe.listen(name) as server:
            with pipe.LocalPipe.connect(name, process) as client:
                server.accept(process)
                with protocol.RecoveryPipeIO(server, timeout=2) as owner:
                    yield owner, client
    assert not pipe._retained


class NumericEngine:
    def __init__(self, *, fault=None):
        self.values, self.writes = [0, 3], []
        self.fault = fault
        self.closed = threading.Event()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.closed.set()

    def read(self):
        return self.values[0]

    def read_keywords(self):
        return self.values[1]

    def set(self, value):
        self._set(0, value)

    def set_keywords(self, value):
        self._set(1, value)

    def _set(self, index, value):
        self.writes.append((index, value))
        if self.fault == index:
            raise OSError("synthetic_restore_fault")
        self.values[index] = value


@pytest.mark.skipif(os.name != "nt", reason="Windows native local IPC")
@pytest.mark.parametrize(
    "ending",
    ["release", "invalid", "malformed", "read_timeout", "deadline", "eof", "keyword_failure"],
)
def test_native_duplex_existing_protocol_restores_numeric_settings_and_cleans_up(ending):
    engine = NumericEngine(fault=1 if ending == "keyword_failure" else None)
    result, failures = [], []
    with native_pair() as (owner, client):
        if ending == "read_timeout":
            owner._timeout = 0.15

        # Sending ready must succeed while the existing reader awaits the next command.
        def run():
            try:
                result.append(
                    wfp_guard.serve(
                        owner.reader,
                        owner.writer,
                        lambda: engine,
                        timeout=0.5 if ending == "read_timeout" else 0.1,
                    )
                )
            except OSError as error:
                failures.append(str(error))
            finally:
                owner.close()

        worker = threading.Thread(target=run)
        worker.start()
        try:
            client.write((json.dumps(SNAPSHOT) + "\n").encode("ascii"))
            assert client.read(timeout=1) == b"ready\n"
            engine.values = [1, 7]
            if ending == "eof":
                client.close()
            elif ending not in ("deadline", "read_timeout"):
                client.write(
                    b"\xff\n"
                    if ending == "malformed"
                    else b"invalid\n"
                    if ending == "invalid"
                    else b"release\n"
                )
            if ending != "eof":
                reply = client.read(timeout=1)
                assert reply == (
                    b"expired\n"
                    if ending == "deadline"
                    else b"failed\n"
                    if ending == "keyword_failure"
                    else b"restored\n"
                )
            worker.join(timeout=2)
            assert not worker.is_alive() and engine.closed.is_set()
            assert engine.writes == [(1, 3), (0, 0)]
            assert engine.values == [0, 7 if ending == "keyword_failure" else 3]
            assert result == (
                []
                if ending == "eof"
                else [
                    2
                    if ending == "deadline"
                    else 1
                    if ending in ("invalid", "malformed", "read_timeout", "keyword_failure")
                    else 0
                ]
            )
            assert failures == (["recovery_pipe_write_failed"] if ending == "eof" else [])
        finally:
            owner.close()
            worker.join(timeout=2)


@pytest.mark.skipif(os.name != "nt", reason="Windows native local IPC")
@pytest.mark.parametrize("failure", ["write", "flush"])
def test_native_ready_delivery_failure_restores_even_after_peer_receives_ready(failure):
    engine, result = NumericEngine(), []
    with native_pair() as (owner, client):

        class FailingOutput:
            ready = False

            def write(self, value):
                count = owner.writer.write(value)
                self.ready = value == "ready\n"
                if self.ready:
                    engine.values = [1, 7]
                    if failure == "write":
                        raise OSError("synthetic_ready_delivery_fault")
                return count

            def flush(self):
                if self.ready and failure == "flush":
                    raise OSError("synthetic_ready_delivery_fault")
                owner.writer.flush()

        def run():
            try:
                result.append(
                    wfp_guard.serve(owner.reader, FailingOutput(), lambda: engine, timeout=1)
                )
            finally:
                owner.close()

        worker = threading.Thread(target=run)
        worker.start()
        try:
            client.write((json.dumps(SNAPSHOT) + "\n").encode("ascii"))
            assert client.read(timeout=1) == b"ready\n"
            assert client.read(timeout=1) == b"failed\n"
            worker.join(timeout=2)
            assert not worker.is_alive() and result == [1]
            assert engine.values == [0, 3] and engine.writes == [(1, 3), (0, 0)]
            assert engine.closed.is_set()
        finally:
            owner.close()
            worker.join(timeout=2)


@pytest.mark.skipif(os.name != "nt", reason="Windows native local IPC")
def test_native_close_cancels_blocked_read_while_write_uses_its_own_handle():
    errors, statuses, entered = [], [], threading.Event()
    with native_pair() as (owner, client):
        kernel = owner._read._kernel
        read_file = kernel.ReadFile

        def submitted(*args):
            result = read_file(*args)
            if args[0] == owner._read._handle:
                statuses.append(0 if result else pipe.c.get_last_error())
                entered.set()
            return result

        kernel.ReadFile = submitted

        def read():
            try:
                owner.reader.readline()
            except OSError as error:
                errors.append(str(error))

        worker = threading.Thread(target=read)
        worker.start()
        try:
            assert entered.wait(timeout=1)
            assert statuses == [997]  # A native pending read, not just a started thread.
            owner.writer.write("ready\n")
            assert client.read() == b"ready\n"
            owner.close()
            worker.join(timeout=1)
            assert not worker.is_alive() and len(errors) == 1
            assert all(connection._handle is None for connection in owner._connections)
        finally:
            owner.close()
            worker.join(timeout=2)
            kernel.ReadFile = read_file
