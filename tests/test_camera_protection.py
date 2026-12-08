import json
import queue
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from gaze_mouse import camera_protection as protection
from gaze_mouse import protection_host, windows_protection_launch
from gaze_mouse.camera_protocol import ERRORS
from gaze_mouse.camera_session import CameraPurpose, CameraState, CleanupPendingError
from gaze_mouse.core import FrameObservation
from gaze_mouse.protection_protocol import ProtectionCommand, ProtectionRequest, decode_request
from gaze_mouse.protection_session import ProtectedCameraSession

SESSION = "a" * 32


def request(command=ProtectionCommand.START, sequence=0, camera=0):
    return ProtectionRequest(SESSION, sequence, command, camera)


def test_preview_requires_its_own_authenticated_command_and_never_enters_poll(model, preview_frame):
    model.owner.dispatch(
        ProtectionRequest(SESSION, 0, ProtectionCommand.START, 0, preview=True).encode()
    )
    model.session.poll_preview = lambda: preview_frame
    query = request(ProtectionCommand.PREVIEW, 1, None)
    encoded = model.owner.dispatch(query.encode())
    reply = protection.decode_reply(encoded, query)
    assert (reply.state, reply.result, reply.cleanup_complete) == (
        CameraState.RUNNING,
        ("preview", preview_frame),
        False,
    )
    with pytest.raises(ValueError, match="unsolicited_protection_preview"):
        protection.decode_reply(encoded, request(ProtectionCommand.POLL, 1, None))
    assert (
        protection.decode_reply(
            model.owner.dispatch(request(ProtectionCommand.POLL, 2, None).encode()),
            request(ProtectionCommand.POLL, 2, None),
        ).result
        is None
    )


def test_preview_is_not_available_from_a_legacy_numeric_only_start(model):
    model.owner.dispatch(request().encode())
    model.session.poll_preview = lambda: pytest.fail("No unrequested camera image")
    with pytest.raises(ValueError, match="preview_not_requested"):
        model.owner.dispatch(request(ProtectionCommand.PREVIEW, 1, None).encode())


def test_face_position_observation_survives_authenticated_helper_envelope(model):
    sample = FrameObservation(10, 1, (0.1,) * 8, 0.3, face_center=(0.45, 0.56))
    model.session.result = ("observation", sample)
    query = request()
    wire = model.owner.dispatch(query.encode())
    assert json.loads(wire)["result"]["v"] == 2
    reply = protection.decode_reply(wire, query)
    assert reply == protection.ProtectionReply(CameraState.RUNNING, ("observation", sample), False)


class Session:
    def __init__(self):
        self.state = CameraState.RUNNING
        self.events = []
        self.result = None
        self.report = {}
        self.stopped = True
        self.closed_state = CameraState.CLOSED

    def start(self):
        self.events.append("start")

    def poll(self):
        return self.result

    def close(self):
        self.events.append("stop")
        self.state = self.closed_state

    def wait(self, timeout):
        assert timeout == 10
        self.events.append("wait")
        return self.stopped

    def diagnostics(self):
        return self.report


@pytest.fixture
def model():
    session, calls = Session(), []
    runtime = SimpleNamespace(
        directory=Path("trusted/runtime"), state_directory=Path("trusted/state")
    )

    def factory(*args, **kwargs):
        calls.append((args, kwargs))
        return session

    owner = protection.ProtectionOwner(runtime, SESSION, session_factory=factory)
    yield SimpleNamespace(owner=owner, session=session, calls=calls, runtime=runtime)
    session.stopped, session.report = True, {}
    session.closed_state = CameraState.CLOSED
    if owner in protection._retained_owners:
        owner.retry_cleanup()
    else:
        owner.close()
    assert owner not in protection._retained_owners


def test_one_session_forwards_only_camera_index_and_fixed_local_paths(model):
    start = request(camera=2)
    assert decode_request(start.encode()) == start
    assert protection.decode_reply(
        model.owner.dispatch(start.encode()), start
    ) == protection.ProtectionReply(CameraState.RUNNING, None)
    assert model.calls == [
        (
            (2, model.runtime.directory, model.runtime.state_directory),
            {"purpose": CameraPurpose.CAPTURE, "policy_consent": True},
        )
    ]
    model.session.result = "observation", FrameObservation(100, 1, (0.1,) * 8)
    poll = request(ProtectionCommand.POLL, 1, None)
    reply = protection.decode_reply(model.owner.dispatch(poll.encode()), poll)
    assert reply.result == model.session.result
    model.session.result = None
    stop = request(ProtectionCommand.STOP, 2, None)
    assert (
        protection.decode_reply(model.owner.dispatch(stop.encode()), stop).state
        is CameraState.CLOSED
    )
    assert model.owner.cleanup_complete and model.session.events == ["start", "stop", "wait"]
    with pytest.raises(ValueError):
        model.owner.dispatch(request(ProtectionCommand.POLL, 3, None).encode())


@pytest.mark.parametrize(
    "field,value",
    [
        ("v", True),
        ("camera", True),
        ("camera", -1),
        ("camera", 11),
        ("session", "b" * 32),
        ("sequence", 1),
        ("sequence", True),
        ("path", "C:/evil.exe"),
        ("sid", "S-1-5-18"),
        ("command", "delete"),
    ],
)
def test_invalid_or_unbound_requests_cannot_construct_a_camera(model, field, value):
    payload = json.loads(request().encode())
    payload[field] = value
    with pytest.raises(ValueError):
        model.owner.dispatch(json.dumps(payload).encode())
    assert not model.calls and not model.session.events


@pytest.mark.parametrize("encoded", [b"", b"x" * 257, b"[]", b"null", b"\xff", b'{"v":1,"v":1}'])
def test_malformed_requests_are_bounded_and_never_accepted(encoded):
    with pytest.raises(ValueError):
        decode_request(encoded)


def test_replayed_start_and_stale_reply_are_not_another_camera_or_observation(model):
    start = request()
    reply = model.owner.dispatch(start.encode())
    with pytest.raises(ValueError, match="out_of_order"):
        model.owner.dispatch(start.encode())
    with pytest.raises(ValueError, match="reply_binding"):
        protection.decode_reply(reply, request(ProtectionCommand.POLL, 1, None))
    assert len(model.calls) == 1


@pytest.mark.parametrize("fault", ["timeout", "retained", "profile", "residue"])
def test_uncertain_cleanup_retains_owner_and_cannot_acknowledge_stop(model, fault):
    model.owner.dispatch(request().encode())
    model.session.stopped = fault != "timeout"
    model.session.report = {
        "cleanup_owner_retained": fault == "retained",
        "profile_created": fault in ("profile", "residue"),
        "profile_removed": fault != "profile",
        "test_acl_removed": True,
        "cleanup_observation": {"status": "unknown"},
    }
    stop = request(ProtectionCommand.STOP, 1, None)
    reply = protection.decode_reply(model.owner.dispatch(stop.encode()), stop)
    assert reply == protection.ProtectionReply(
        CameraState.CLEANUP_PENDING, ("error", ERRORS["isolation_cleanup_failed"]), False
    )
    assert model.owner in protection._retained_owners and not model.owner.cleanup_complete


@pytest.mark.parametrize("retry_fails", [False, True])
def test_owner_retries_actual_session_cleanup_before_acknowledging(model, monkeypatch, retry_fails):
    model.owner.dispatch(request().encode())
    model.session.report = {"cleanup_owner_retained": True}
    model.owner.dispatch(request(ProtectionCommand.STOP, 1, None).encode())

    def retry():
        model.session.events.append("retry_cleanup")
        if retry_fails:
            raise RuntimeError("session_cleanup_pending")
        model.session.report = {"cleanup_owner_retained": False}

    monkeypatch.setattr(model.session, "retry_cleanup", retry, raising=False)
    before = len(model.session.events)
    if retry_fails:
        with pytest.raises(RuntimeError, match="session_cleanup_pending"):
            model.owner.retry_cleanup()
        assert model.session.events[before:] == ["retry_cleanup"]
        assert model.owner in protection._retained_owners and not model.owner.cleanup_complete
    else:
        model.owner.retry_cleanup()
        assert model.session.events[before:] == ["retry_cleanup", "stop", "wait"]
        assert model.owner.cleanup_complete and model.owner not in protection._retained_owners
    assert len(model.calls) == 1


@pytest.mark.parametrize(
    "state", [CameraState.IDLE, CameraState.PREPARING, CameraState.RUNNING, CameraState.STOPPING]
)
def test_owner_cannot_acknowledge_cleanup_while_the_session_is_nonterminal(model, state):
    model.owner.dispatch(request().encode())
    model.session.closed_state = state
    stop = request(ProtectionCommand.STOP, 1, None)
    reply = protection.decode_reply(model.owner.dispatch(stop.encode()), stop)
    assert reply.state is CameraState.CLEANUP_PENDING and not reply.cleanup_complete
    assert model.owner in protection._retained_owners
    assert not model.owner.cleanup_complete


def test_pending_poll_never_retries_or_forwards_a_frame_and_only_explicit_retry_can_finish(
    model, monkeypatch
):
    model.owner.dispatch(request().encode())
    model.session.report = {"cleanup_owner_retained": True}
    model.owner.dispatch(request(ProtectionCommand.STOP, 1, None).encode())
    before = list(model.session.events)
    model.session.result = "observation", FrameObservation(100, 1, (0.1,) * 8)
    poll = request(ProtectionCommand.POLL, 2, None)
    reply = protection.decode_reply(model.owner.dispatch(poll.encode()), poll)
    assert reply == protection.ProtectionReply(
        CameraState.CLEANUP_PENDING, ("error", ERRORS["isolation_cleanup_failed"]), False
    )
    assert model.session.events == before

    def retry():
        model.session.events.append("retry_cleanup")
        model.session.report = {"cleanup_owner_retained": False}
        model.session.result = None

    monkeypatch.setattr(model.session, "retry_cleanup", retry, raising=False)
    command = request(ProtectionCommand.RETRY_CLEANUP, 3, None)
    reply = protection.decode_reply(model.owner.dispatch(command.encode()), command)
    assert reply == protection.ProtectionReply(CameraState.CLOSED, None, True)
    assert model.session.events[len(before) :] == ["retry_cleanup", "stop", "wait"]
    assert len(model.calls) == 1


def test_retry_before_stop_and_repeated_stop_cannot_be_used_as_implicit_retry(model):
    model.owner.dispatch(request().encode())
    before = list(model.session.events)
    with pytest.raises(ValueError, match="not_pending"):
        model.owner.dispatch(request(ProtectionCommand.RETRY_CLEANUP, 1, None).encode())
    assert model.session.events == before
    model.session.report = {"cleanup_owner_retained": True}
    model.owner.dispatch(request(ProtectionCommand.STOP, 1, None).encode())
    before = list(model.session.events)
    with pytest.raises(ValueError, match="explicit_retry"):
        model.owner.dispatch(request(ProtectionCommand.STOP, 2, None).encode())
    assert model.session.events == before


def test_gui_and_owner_keep_one_bound_channel_until_explicit_cleanup_finishes(model, monkeypatch):
    commands, responses = queue.Queue(), queue.Queue()
    observed, errors, verified = [], [], []
    model.session.report = {"cleanup_owner_retained": True}

    def retry():
        model.session.events.append("actual_retry")
        model.session.report = {"cleanup_owner_retained": False}

    monkeypatch.setattr(model.session, "retry_cleanup", retry, raising=False)
    peer = SimpleNamespace(pid=42, verify=lambda pid: verified.append(pid))

    def server_read(**kwargs):
        value = commands.get(timeout=kwargs["timeout"])
        if value is None:
            raise OSError("Disconnected")
        observed.append(decode_request(value))
        return value

    connection = SimpleNamespace(read=server_read, write=lambda value, **kw: responses.put(value))

    def serve():
        try:
            protection.serve(connection, peer, model.owner)
        except Exception as error:
            errors.append(error)

    server = threading.Thread(target=serve)

    def close():
        commands.put(None)
        server.join(2)
        assert not server.is_alive()

    launch = SimpleNamespace(
        preview_available=False,
        start=lambda *a, **kw: None,
        close=close,
        peer=peer,
        connection=SimpleNamespace(
            write=lambda value, **kw: commands.put(value),
            read=lambda **kw: responses.get(timeout=kw["timeout"]),
        ),
    )

    monkeypatch.setattr("gaze_mouse.protection_session.ProtectionLaunch", lambda: launch)
    gui = ProtectedCameraSession(0, model.runtime.directory, model.runtime.state_directory)
    gui._cancel.wait = lambda seconds: True
    gui._state = CameraState.PREPARING
    gui._thread = threading.Thread(target=gui._run)
    # Both endpoints must bind to the same nonce; no saved report supplies it.
    monkeypatch.setattr("gaze_mouse.protection_session.uuid4", lambda: SimpleNamespace(hex=SESSION))
    server.start()
    gui._thread.start()
    try:
        deadline = time.monotonic() + 2
        while gui.state is not CameraState.CLEANUP_PENDING and time.monotonic() < deadline:
            threading.Event().wait(0.005)
        assert gui.state is CameraState.CLEANUP_PENDING and not gui.wait(0)
        assert model.session.events == ["start", "stop", "wait"]
        gui.retry_cleanup()
        assert gui.wait(3) and model.owner.cleanup_complete
        assert errors == [] and model.session.events.count("actual_retry") == 1
        assert [request.sequence for request in observed] == list(range(len(observed)))
        assert observed[0].command is ProtectionCommand.START
        assert observed[-1].command is ProtectionCommand.RETRY_CLEANUP
        assert len(verified) >= 3 * len(observed)
        assert not gui.diagnostics()["cleanup_owner_retained"]
    finally:
        gui.abandon_cleanup()
        assert gui.wait(3)
        commands.put(None)
        server.join(2)


@pytest.mark.parametrize("complete,result", [(True, None), (False, None), (False, "camera_failed")])
def test_pending_response_requires_bounded_cleanup_error_and_cannot_claim_completion(
    complete, result
):
    stop = request(ProtectionCommand.STOP, 1, None)
    encoded = json.dumps(
        {
            "v": 1,
            "session": SESSION,
            "sequence": 1,
            "state": "cleanup_pending",
            "result": None
            if result is None
            else json.loads(protection.encode_message("error", result)),
            "cleanup_complete": complete,
        }
    ).encode()
    with pytest.raises(ValueError, match="cleanup_pending_reply"):
        protection.decode_reply(encoded, stop)


@pytest.mark.parametrize(
    "state", [CameraState.IDLE, CameraState.PREPARING, CameraState.RUNNING, CameraState.STOPPING]
)
def test_stop_reply_requires_terminal_state_even_with_cleanup_true(state):
    stop = request(ProtectionCommand.STOP, 1, None)
    encoded = json.dumps(
        {
            "v": 1,
            "session": SESSION,
            "sequence": 1,
            "state": state.value,
            "result": None,
            "cleanup_complete": True,
        }
    ).encode()
    with pytest.raises(ValueError, match="cleanup_reply_not_stopped"):
        protection.decode_reply(encoded, stop)


@pytest.mark.parametrize(
    "state,kind,valid",
    [
        (CameraState.CLOSED, None, True),
        (CameraState.FAILED, None, True),
        (CameraState.FAILED, "error", True),
        (CameraState.CLOSED, "error", False),
        (CameraState.CLOSED, "observation", False),
        (CameraState.FAILED, "observation", False),
    ],
)
def test_stop_reply_cannot_publish_a_frame_or_hide_failure_as_closed(state, kind, valid):
    stop = request(ProtectionCommand.STOP, 1, None)
    result = (
        None
        if kind is None
        else json.loads(
            protection.encode_message(
                kind, "camera_failed" if kind == "error" else FrameObservation(100, 1, (0.1,) * 8)
            )
        )
    )
    encoded = json.dumps(
        {
            "v": 1,
            "session": SESSION,
            "sequence": 1,
            "state": state.value,
            "result": result,
            "cleanup_complete": True,
        }
    ).encode()
    if valid:
        assert protection.decode_reply(encoded, stop) == protection.ProtectionReply(
            state, None if kind is None else ("error", ERRORS["camera_failed"]), True
        )
    else:
        with pytest.raises(ValueError, match="cleanup_reply_has_invalid_result"):
            protection.decode_reply(encoded, stop)


@pytest.mark.parametrize("ending", ["disconnect", "bad_command", "peer_exit"])
def test_transport_failure_always_stops_session_before_returning(model, ending):
    messages = [request().encode()]
    writes = []

    def read(**kwargs):
        if messages:
            return messages.pop()
        if ending == "bad_command":
            return b"untrusted data"
        raise OSError("disconnected")

    def verify(pid):
        if writes and ending == "peer_exit":
            raise OSError("process exited")

    connection = SimpleNamespace(read=read, write=lambda value, **kw: writes.append(value))
    peer = SimpleNamespace(pid=42, verify=verify)
    with pytest.raises((OSError, ValueError)):
        protection.serve(connection, peer, model.owner)
    assert model.session.events == ["start", "stop", "wait"] and model.owner.cleanup_complete


def test_error_response_does_not_expose_native_messages_or_paths(model):
    model.session.state = CameraState.FAILED
    model.session.result = "error", "unexpected path or native message"
    start = request()
    reply = model.owner.dispatch(start.encode())
    assert b"unexpected" not in reply
    assert protection.decode_reply(reply, start).result == ("error", ERRORS["isolation_failed"])


def test_real_protection_host_and_launch_remain_blocked_before_native_apis(monkeypatch):
    monkeypatch.setattr(protection_host, "PROTECTION_HOST_ACTIVATION_BLOCK", "explicit-test-block")
    monkeypatch.setattr(
        protection_host, "ProtectedRuntime", lambda: pytest.fail("No native runtime")
    )
    monkeypatch.setattr(
        windows_protection_launch, "_api", lambda: pytest.fail("No UAC or native API")
    )
    with pytest.raises(RuntimeError, match="activation_blocked"):
        protection_host.main(["--endpoint", "invalid", "--gui-pid", "42", "--session", SESSION])
    with pytest.raises(RuntimeError, match="activation_blocked"):
        windows_protection_launch.ProtectionLaunch().start(SESSION, elevation_consent=True)
    with pytest.raises(ValueError, match="consent_required"):
        windows_protection_launch.ProtectionLaunch().start(SESSION)


def test_failed_stop_is_not_automatically_retried_by_serve_finally(model):
    commands = iter([request().encode(), request(ProtectionCommand.STOP, 1, None).encode()])
    model.session.stopped = False
    connection = SimpleNamespace(read=lambda **kw: next(commands), write=lambda *args, **kw: None)
    peer = SimpleNamespace(pid=42, verify=lambda pid: None)
    with pytest.raises(RuntimeError, match="cleanup_pending"):
        protection.serve(connection, peer, model.owner)
    assert model.session.events == ["start", "stop", "wait"]


def test_local_disconnect_recovery_uses_same_product_owner_and_requires_each_confirmation(
    model, monkeypatch
):
    model.owner.dispatch(request().encode())
    model.session.report = {"cleanup_owner_retained": True}
    model.owner.dispatch(request(ProtectionCommand.STOP, 1, None).encode())
    before = list(model.session.events)
    choices, attempts = [], []

    def confirm():
        choices.append("confirm")
        assert model.session.events == before + ([] if len(choices) == 1 else ["actual_retry"])
        return True

    def retry():
        assert len(choices) == len(attempts) + 1
        model.session.events.append("actual_retry")
        attempts.append("retry")
        if len(attempts) == 1:
            raise CleanupPendingError("still_owned")
        model.session.report = {"cleanup_owner_retained": False}

    monkeypatch.setattr(protection_host, "_confirm_cleanup_retry", confirm)
    monkeypatch.setattr(model.session, "retry_cleanup", retry, raising=False)
    protection_host._retry_retained_cleanup(model.owner)
    assert model.session.events == before + ["actual_retry", "actual_retry", "stop", "wait"]
    assert choices == ["confirm", "confirm"] and len(model.calls) == 1
    assert model.owner.cleanup_complete and model.owner not in protection._retained_owners


def test_worker_environment_uses_os_paths_and_drops_ambient_secrets(model, monkeypatch, tmp_path):
    calls = []

    class Function:
        def __call__(self, buffer, size):
            buffer.value = "C:\\Windows"
            return len(buffer.value)

    monkeypatch.setattr(
        protection_host, "_api", lambda: SimpleNamespace(GetWindowsDirectoryW=Function())
    )
    monkeypatch.setattr(
        protection_host, "_known_folder", lambda identifier: Path("C:/OS-known-user-folder")
    )
    monkeypatch.setenv("JEV_API_KEY", "not-forwarded")
    monkeypatch.setenv("PYTHONPATH", "untrusted/python")
    monkeypatch.setenv("SystemRoot", "C:/untrusted")
    model.runtime.state_directory = tmp_path
    model.runtime._pin = lambda path, **kw: calls.append((path, kw))
    environment = protection_host._fixed_environment(model.runtime)
    assert environment["SystemRoot"] == "C:\\Windows"
    assert "JEV_API_KEY" not in environment and "PYTHONPATH" not in environment
    assert environment["LOCALAPPDATA"] == str(Path("C:/OS-known-user-folder"))
    assert calls == [(tmp_path / "temp", {"directory": True})]
