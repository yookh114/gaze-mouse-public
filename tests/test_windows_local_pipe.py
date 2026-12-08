import ctypes as c
import os
import threading
from types import SimpleNamespace

import pytest

from gaze_mouse import windows_local_pipe as pipe


def test_camera_pipe_limit_does_not_enlarge_default_diagnostic_messages(fake):
    owner = pipe.LocalPipe(fake, 10, pipe._State.VERIFIED, message_limit=pipe.CAMERA_MESSAGE_LIMIT)
    try:
        fake.count = 4096
        owner.write(b"x" * 4096)
        with pytest.raises(ValueError, match="invalid_pipe_message"):
            owner.write(b"x" * 4097)
        fake.count = 3
        assert owner.read() == b"123"
        assert ("read", 10, 4097) in fake.calls
    finally:
        owner.close()
    with pytest.raises(ValueError, match="message_limit"):
        pipe.LocalPipe(fake, 10, pipe._State.VERIFIED, message_limit=True)


class KernelModel:
    def __init__(self, *, status=0, wait=0, completion=0, count=3):
        self.status, self.wait, self.completion, self.count = status, wait, completion, count
        self.calls = []
        self.error = 0
        self.cancelled = False
        self.cancel_pending = False

    def CreateEventW(self, *args):
        assert args == (None, True, False, None)
        return 20

    def CloseHandle(self, handle):
        self.calls.append(("close", handle))
        return True

    def ConnectNamedPipe(self, handle, overlap):
        self.calls.append(("connect", handle))
        self.error = self.status
        return not self.status

    def ReadFile(self, handle, buffer, size, count, overlap):
        self.calls.append(("read", handle, size))
        buffer[:3] = b"123"
        self.error = self.status
        return not self.status

    def WriteFile(self, handle, buffer, size, count, overlap):
        self.calls.append(("write", handle, size))
        self.error = self.status
        return not self.status

    def WaitForSingleObject(self, handle, milliseconds):
        self.calls.append(("wait", handle, milliseconds))
        return self.wait

    def GetOverlappedResult(self, handle, overlap, count, wait):
        assert wait is False
        self.calls.append(("result", handle))
        self.error = (996 if self.cancel_pending else 995) if self.cancelled else self.completion
        count._obj.value = self.count
        return not self.error

    def CancelIoEx(self, handle, overlap):
        self.calls.append(("cancel", handle))
        self.cancelled = True
        return True


@pytest.fixture
def fake(monkeypatch):
    kernel = KernelModel()
    monkeypatch.setattr(pipe.c, "get_last_error", lambda: kernel.error)
    return kernel


@pytest.mark.parametrize("status", [0, 997])
@pytest.mark.parametrize("kind", ["read", "write"])
def test_immediate_and_overlapped_messages_release_event_and_owned_pipe(fake, status, kind):
    fake.status = status
    owner = pipe.LocalPipe(fake, 10, pipe._State.VERIFIED)
    if kind == "read":
        assert owner.read(timeout=0.2) == b"123"
    else:
        owner.write(b"123", timeout=0.2)
    owner.close()
    owner.close()
    assert owner._operation is owner._handle is None
    assert fake.calls == [
        (kind, 10, 513 if kind == "read" else 3),
        *([("wait", 20, 200)] if status else []),
        ("result", 10),
        ("close", 20),
        ("close", 10),
    ]


@pytest.mark.parametrize("status,completion,expected", [(109, 0, 109), (234, 0, 234), (997, 5, 5)])
def test_disconnect_oversize_and_completion_error_poison_connection(
    fake, status, completion, expected
):
    fake.status, fake.completion = status, completion
    owner = pipe.LocalPipe(fake, 10, pipe._State.VERIFIED)
    with pytest.raises(pipe.LocalPipeError) as result:
        owner.read()
    assert (result.value.reason, result.value.native_status) == ("pipe_io_failed", expected)
    with pytest.raises(pipe.LocalPipeError, match="not_verified"):
        owner.write(b"123")
    owner.close()
    assert fake.calls[-2:] == [("close", 20), ("close", 10)]


@pytest.mark.parametrize("count", [0, 513])
def test_invalid_read_lengths_are_not_empty_or_truncated_success(fake, count):
    fake.count = count
    owner = pipe.LocalPipe(fake, 10, pipe._State.VERIFIED)
    with pytest.raises(pipe.LocalPipeError, match="message_invalid"):
        owner.read()
    owner.close()


@pytest.mark.parametrize("wait", [258, 0xFFFFFFFF])
def test_timeout_or_failed_wait_cancels_and_confirms_completion_before_free(fake, wait):
    fake.status, fake.wait = 997, wait
    owner = pipe.LocalPipe(fake, 10, pipe._State.VERIFIED)
    with pytest.raises(pipe.LocalPipeError, match="timeout" if wait == 258 else "wait_failed"):
        owner.read(timeout=0.01)
    assert owner._operation is None
    assert fake.calls == [
        ("read", 10, 513),
        ("wait", 20, 10),
        ("cancel", 10),
        ("wait", 20, 2000),
        ("result", 10),
        ("close", 20),
    ]
    owner.close()


def test_cancel_request_without_completion_retains_buffer_event_and_owner(fake):
    fake.status, fake.wait, fake.cancel_pending = 997, 258, True
    owner = pipe.LocalPipe(fake, 10, pipe._State.VERIFIED)
    try:
        with pytest.raises(pipe.PipeCleanupPending) as result:
            owner.read(timeout=0.01)
        assert result.value.owner is owner and owner in pipe._retained
        overlap, buffer = owner._operation
        assert overlap.event == 20 and buffer.raw.startswith(b"123")
        assert not any(call[0] == "close" for call in fake.calls)
        with pytest.raises(pipe.PipeCleanupPending):
            owner.close()
        fake.cancel_pending = False
        owner.close()
        assert owner not in pipe._retained and owner._operation is None
        assert fake.calls[-2:] == [("close", 20), ("close", 10)]
    finally:
        fake.cancel_pending = False
        owner.close()


def test_incomplete_result_even_after_signalled_event_cancels_before_free(fake):
    fake.status, fake.completion = 997, 996
    owner = pipe.LocalPipe(fake, 10, pipe._State.VERIFIED)
    with pytest.raises(pipe.LocalPipeError) as result:
        owner.read()
    assert result.value.native_status == 996
    assert ("cancel", 10) in fake.calls
    assert fake.calls[-1] == ("close", 20)
    owner.close()


@pytest.mark.parametrize("handle", [10, 20])
def test_failed_close_keeps_owner_until_explicit_retry(fake, handle):
    closing = fake.CloseHandle
    fake.CloseHandle = lambda value: False if value == handle else closing(value)
    owner = pipe.LocalPipe(fake, 10, pipe._State.VERIFIED)
    try:
        with pytest.raises(pipe.PipeCleanupPending) as result:
            if handle == 20:
                owner.read()
            else:
                owner.close()
        assert result.value.owner is owner and owner in pipe._retained
        fake.CloseHandle = closing
        owner.close()
        assert owner._operation is owner._handle is None
        assert owner not in pipe._retained
    finally:
        fake.CloseHandle = closing
        owner.close()


def test_interrupted_submission_never_releases_possibly_pending_buffer(fake):
    def interrupt(*args):
        raise KeyboardInterrupt

    fake.ReadFile = interrupt
    owner = pipe.LocalPipe(fake, 10, pipe._State.VERIFIED)
    with pytest.raises(KeyboardInterrupt):
        owner.read()
    assert fake.calls == [
        ("cancel", 10),
        ("wait", 20, 2000),
        ("result", 10),
        ("close", 20),
    ]
    owner.close()


def test_close_from_another_thread_requests_cancel_before_releasing_active_buffer(fake):
    entered, completed = threading.Event(), threading.Event()
    failures = []
    fake.status = 997

    def wait(handle, milliseconds):
        entered.set()
        assert completed.wait(timeout=1)
        return 0

    cancel = fake.CancelIoEx

    def stop(*args):
        result = cancel(*args)
        completed.set()
        return result

    fake.WaitForSingleObject, fake.CancelIoEx = wait, stop
    owner = pipe.LocalPipe(fake, 10, pipe._State.VERIFIED)

    def read():
        try:
            owner.read()
        except pipe.LocalPipeError as error:
            failures.append((error.reason, error.native_status))

    worker = threading.Thread(target=read)
    worker.start()
    try:
        assert entered.wait(timeout=1)
        assert owner._operation is not None and owner._io_pending
        with pytest.raises(pipe.LocalPipeError):
            owner.write(b"123")
        owner.close()
        worker.join(timeout=1)
        assert not worker.is_alive()
        assert failures == [("pipe_io_failed", 995)]
        assert fake.calls == [
            ("read", 10, 513),
            ("cancel", 10),
            ("result", 10),
            ("close", 20),
            ("close", 10),
        ]
        assert owner._operation is owner._handle is None
    finally:
        completed.set()
        worker.join(timeout=1)
        owner.close()


def test_close_wait_failure_retains_active_operation_until_completion_and_explicit_retry(fake):
    entered, completed = threading.Event(), threading.Event()
    failures = []
    fake.status = 997

    def wait(handle, milliseconds):
        entered.set()
        assert completed.wait(timeout=1)
        return 0

    fake.WaitForSingleObject = wait
    owner = pipe.LocalPipe(fake, 10, pipe._State.VERIFIED)
    lock = owner._run_lock

    class TimedLock:
        def acquire(self, *, blocking=True, timeout=-1):
            if timeout != -1:
                return False
            return lock.acquire(blocking=blocking)

        def release(self):
            lock.release()

    owner._run_lock = TimedLock()

    def read():
        try:
            owner.read()
        except pipe.LocalPipeError as error:
            failures.append(error.native_status)

    worker = threading.Thread(target=read)
    worker.start()
    try:
        assert entered.wait(timeout=1)
        with pytest.raises(pipe.PipeCleanupPending):
            owner.close()
        assert owner in pipe._retained and owner._operation is not None
        assert not any(call[0] == "close" for call in fake.calls)
        completed.set()
        worker.join(timeout=1)
        assert not worker.is_alive() and failures == [995]
        assert owner._operation is not None and not owner._io_pending
        assert not any(call[0] == "close" for call in fake.calls)
        owner._run_lock = lock
        owner.close()
        assert owner not in pipe._retained and owner._operation is owner._handle is None
        assert fake.calls[-2:] == [("close", 20), ("close", 10)]
    finally:
        completed.set()
        worker.join(timeout=1)
        owner._run_lock = lock
        owner.close()


@pytest.mark.parametrize("fault", [None, "copy", "interrupt"])
def test_directional_copy_is_minimal_noninherited_and_owns_partial_capture(fake, fault):
    copies = []

    def copy(source, handle, target, output, rights, inherit, options):
        copies.append((source, handle, target, rights, inherit, options))
        output._obj.value = 11
        if fault == "interrupt":
            raise KeyboardInterrupt
        return fault != "copy"

    fake.GetCurrentProcess, fake.DuplicateHandle = lambda: -1, copy
    owner = pipe.LocalPipe(fake, 10, pipe._State.VERIFIED)
    try:
        if fault:
            with pytest.raises(KeyboardInterrupt if fault == "interrupt" else pipe.LocalPipeError):
                owner.duplicate(pipe.PipeDirection.READ)
        else:
            with owner.duplicate(pipe.PipeDirection.READ) as reader:
                assert reader.read() == b"123"
                with pytest.raises(pipe.LocalPipeError, match="wrong_direction"):
                    reader.write(b"123")
            with owner.duplicate(pipe.PipeDirection.WRITE) as writer:
                writer.write(b"123")
                with pytest.raises(pipe.LocalPipeError, match="wrong_direction"):
                    writer.read()
        assert copies == [(-1, 10, -1, 0x120081, False, 0)] + (
            [(-1, 10, -1, 0x120102, False, 0)] if fault is None else []
        )
        assert ("close", 11) in fake.calls
    finally:
        owner.close()


@pytest.mark.parametrize("message", [b"", b"x" * 513, "123", 123, None])
def test_invalid_outgoing_messages_are_rejected_before_event_or_write(fake, message):
    owner = pipe.LocalPipe(fake, 10, pipe._State.VERIFIED)
    with pytest.raises(ValueError, match="message"):
        owner.write(message)
    assert fake.calls == []
    owner.close()


@pytest.mark.parametrize("query_fails", [False, True])
def test_unexpected_or_unqueryable_peer_never_gets_a_verified_channel(fake, query_fails):
    pin = pipe.ProcessPin.__new__(pipe.ProcessPin)

    def verify(pid):
        raise pipe.LocalPipeError("pipe_peer_mismatch")

    pin.verify = verify

    def query(handle, output):
        output._obj.value = 43
        return not query_fails

    fake.GetNamedPipeClientProcessId = query
    owner = pipe.LocalPipe(fake, 10, pipe._State.LISTENING)
    with pytest.raises(pipe.LocalPipeError, match="query_failed" if query_fails else "mismatch"):
        owner.accept(pin)
    with pytest.raises(pipe.LocalPipeError, match="not_verified"):
        owner.read()
    owner.close()


def test_client_uses_minimal_rights_identification_only_and_checks_os_server_pid(monkeypatch, fake):
    calls = []

    def create(endpoint, rights, sharing, security, disposition, flags, template):
        assert endpoint == name
        calls.append((rights, sharing, security, disposition, flags, template))
        return 10

    def mode(handle, value, maximum, timeout):
        assert (handle, value._obj.value, maximum, timeout) == (10, 2, None, None)
        return True

    def query(handle, output):
        output._obj.value = 42
        return True

    expected = pipe.ProcessPin.__new__(pipe.ProcessPin)
    expected.verify = lambda pid: calls.append(("verify", pid))
    fake.CreateFileW, fake.SetNamedPipeHandleState = create, mode
    fake.GetNamedPipeServerProcessId = query
    monkeypatch.setattr(pipe, "_api", lambda: fake)
    name = pipe.new_endpoint()
    with pipe.LocalPipe.connect(name, expected):
        pass
    assert calls == [(0x120183, 0, None, 3, 0x40110000, None), ("verify", 42)]


@pytest.mark.parametrize("status", [0, 535, 997])
def test_accept_queries_actual_client_and_is_single_use(fake, status):
    fake.status = status
    queried = []
    expected = pipe.ProcessPin.__new__(pipe.ProcessPin)
    expected.verify = lambda pid: queried.append(pid)

    def peer(handle, output):
        assert handle == 10
        output._obj.value = 42
        return True

    fake.GetNamedPipeClientProcessId = peer
    owner = pipe.LocalPipe(fake, 10, pipe._State.LISTENING)
    owner.accept(expected)
    assert queried == [42] and owner._state is pipe._State.VERIFIED
    with pytest.raises(pipe.LocalPipeError, match="not_listening"):
        owner.accept(expected)
    owner.close()


@pytest.mark.parametrize("fault", ["different_pid", "exited", "time", "closed"])
def test_process_pin_rejects_replaced_exited_or_released_process_without_lookup(fault):
    pin = pipe.ProcessPin.__new__(pipe.ProcessPin)
    pin.pid, pin._created = 42, 100
    pin._handle = None if fault == "closed" else 10
    pin._kernel = SimpleNamespace(
        WaitForSingleObject=lambda *args: 0 if fault == "exited" else 258,
        GetProcessId=lambda *args: 42,
    )
    pin._creation_time = lambda: 101 if fault == "time" else 100
    with pytest.raises(pipe.LocalPipeError, match="peer_mismatch"):
        pin.verify(43 if fault == "different_pid" else 42)


@pytest.mark.parametrize("fault", [None, "copy", "interrupt", "pid", "time", "exited"])
def test_pin_owns_minimal_noninherited_duplicate_and_closes_failed_capture(monkeypatch, fault):
    calls = []

    def copy(source, handle, target, output, rights, inherit, options):
        assert (source, handle, target, rights, inherit, options) == (-1, 7, -1, 0x101000, False, 0)
        output._obj.value = 11
        if fault == "interrupt":
            raise KeyboardInterrupt
        return fault != "copy"

    def times(handle, created, exited, kernel, user):
        assert handle == 11
        created._obj.dwLowDateTime = 100
        return fault != "time"

    api = SimpleNamespace(
        GetCurrentProcess=lambda: -1,
        DuplicateHandle=copy,
        GetProcessId=lambda handle: 0 if fault == "pid" else 42,
        GetProcessTimes=times,
        WaitForSingleObject=lambda *args: 0 if fault == "exited" else 258,
        CloseHandle=lambda handle: calls.append(("close", handle)) or True,
    )
    monkeypatch.setattr(pipe, "_api", lambda: api)
    monkeypatch.setattr(pipe.c, "get_last_error", lambda: 5)
    if fault:
        with pytest.raises(KeyboardInterrupt if fault == "interrupt" else pipe.LocalPipeError):
            pipe.ProcessPin(7)
    else:
        with pipe.ProcessPin(7) as pin:
            pin.verify(42)
            assert pin.pid == 42
        pin.close()
    assert calls == [("close", 11)]


def test_pin_close_failure_keeps_duplicated_handle_owner_until_retry():
    pin = pipe.ProcessPin.__new__(pipe.ProcessPin)
    pin._handle = 11
    pin._kernel = SimpleNamespace(CloseHandle=lambda handle: False)
    try:
        with pytest.raises(pipe.PipeCleanupPending) as result:
            pin.close()
        assert result.value.owner is pin and pin in pipe._retained
        assert pin._handle == 11
    finally:
        pin._kernel.CloseHandle = lambda handle: True
        pin.close()
    assert pin._handle is None and pin not in pipe._retained


@pytest.mark.parametrize("timeout", [0, -1, 31, True, float("nan"), float("inf")])
def test_bad_deadlines_never_submit_io(fake, timeout):
    owner = pipe.LocalPipe(fake, 10, pipe._State.VERIFIED)
    with pytest.raises(ValueError, match="timeout"):
        owner.read(timeout=timeout)
    assert fake.calls == []
    owner.close()


@pytest.mark.parametrize("value", ["", "\\\\other\\pipe\\name", "C:\\file", pipe._PREFIX + "../x"])
def test_nonlocal_or_unbounded_names_rejected_before_native_load(monkeypatch, value):
    monkeypatch.setattr(pipe, "_api", lambda: pytest.fail("No native API"))
    with pytest.raises(ValueError, match="endpoint"):
        pipe.LocalPipe.listen(value)


def test_new_server_has_explicit_logon_acl_single_instance_and_no_inheritance(monkeypatch, fake):
    events = []
    descriptor = c.create_string_buffer(100)

    def convert(sddl, revision, pointer, size):
        events.append(sddl)
        pointer._obj.value = c.addressof(descriptor)
        assert revision == 1 and size is None
        return True

    def create(endpoint, flags, mode, instances, output_size, input_size, deadline, attributes):
        assert endpoint == name
        assert (flags, mode, instances, output_size, input_size, deadline) == (
            0x40080003,
            14,
            1,
            513,
            513,
            1000,
        )
        assert attributes._obj.inherit == 0
        assert attributes._obj.descriptor == c.addressof(descriptor)
        return 10

    fake.CreateNamedPipeW = create
    fake.LocalFree = lambda pointer: events.append("free") or None
    monkeypatch.setattr(pipe, "_api", lambda: fake)
    monkeypatch.setattr(pipe, "_logon_sid", lambda kernel: "S-1-5-5-10-20")
    monkeypatch.setattr(
        pipe,
        "_security",
        lambda: SimpleNamespace(ConvertStringSecurityDescriptorToSecurityDescriptorW=convert),
    )
    name = pipe.new_endpoint()
    owner = pipe.LocalPipe.listen(name)
    owner.close()
    assert events == ["D:P(A;;0x0012019f;;;S-1-5-5-10-20)", "free"]


@pytest.mark.skipif(os.name != "nt", reason="Windows native local IPC")
def test_native_local_messages_duplicate_instance_timeout_and_disconnect():
    kernel = pipe._api()
    name = pipe.new_endpoint()
    with pipe.ProcessPin(kernel.GetCurrentProcess()) as process:
        with pipe.LocalPipe.listen(name) as server:
            with pytest.raises(pipe.LocalPipeError) as result:
                pipe.LocalPipe.listen(name)
            assert result.value.reason == "pipe_create_failed"
            with pipe.LocalPipe.connect(name, process) as client:
                server.accept(process)
                client.write(b"123")
                assert server.read() == b"123"
                server.write(b"456")
                assert client.read() == b"456"
                with pytest.raises(pipe.LocalPipeError, match="timeout"):
                    server.read(timeout=0.02)
                assert server._operation is None
    with pipe.ProcessPin(kernel.GetCurrentProcess()) as process:
        with pipe.LocalPipe.listen(pipe.new_endpoint()) as unused:
            with pytest.raises(pipe.LocalPipeError, match="timeout"):
                unused.accept(process, timeout=0.02)
            assert unused._operation is None
        name = pipe.new_endpoint()
        with pipe.LocalPipe.listen(name) as server:
            client = pipe.LocalPipe.connect(name, process)
            try:
                server.accept(process)
            finally:
                client.close()
            with pytest.raises(pipe.LocalPipeError) as result:
                server.read()
            assert result.value.native_status in (109, 232, 233)
    assert not pipe._retained
