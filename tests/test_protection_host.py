"""Disconnected-helper cleanup with API doubles; never displays UI or launches UAC."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from gaze_mouse import protection_host as host
from gaze_mouse.camera_session import CleanupPendingError

SESSION = "a" * 32


@pytest.mark.parametrize("response,expected", [(4, True), (2, False), (0, None), (1, None)])
def test_native_cleanup_prompt_defaults_to_cancel_and_accepts_only_explicit_retry(
    monkeypatch, response, expected
):
    calls = []

    def message_box(window, text, title, flags):
        calls.append((window, text, title, flags))
        return response

    monkeypatch.setattr(
        host.c,
        "WinDLL",
        lambda library, **kwargs: (
            SimpleNamespace(MessageBoxW=message_box)
            if library == "user32"
            else pytest.fail("No camera, policy or other native API")
        ),
    )
    if expected is None:
        with pytest.raises(RuntimeError, match="cleanup_confirmation_failed"):
            host._confirm_cleanup_retry()
    else:
        assert host._confirm_cleanup_retry() is expected
    window, text, title, flags = calls.pop()
    assert not calls and window is None and title == "Gaze Mouse · 격리 정리 확인"
    assert flags == 0x5 | 0x30 | 0x100  # Retry/Cancel, warning, Cancel is the default.
    assert "촬영을 재개하지 않습니다" in text
    assert "완료를 확인하지 못했습니다" in text
    assert "도우미와 정리 기록을 보존" in text


@pytest.fixture
def disconnected_host(monkeypatch):
    events, decisions, faults = [], [], {}

    class Owner:
        cleanup_complete = False

        def retry_cleanup(self):
            events.append("retry")
            if faults.get("retry"):
                raise faults["retry"]
            self.cleanup_complete = True

    owner = Owner()
    runtime = SimpleNamespace(
        executable=Path("C:/fixed/GazeMouse-Protection.exe"),
        open=lambda: events.append("runtime_open"),
        close=lambda: events.append("runtime_close"),
    )
    peer = SimpleNamespace(close=lambda: events.append("peer_close"))
    connection = SimpleNamespace(close=lambda: events.append("pipe_close"))

    def confirm():
        events.append("confirm")
        result = decisions.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    def serve(*args):
        assert args == (connection, peer, owner)
        if faults.get("already_clean"):
            events.append("serve_cleanup_complete")
            owner.cleanup_complete = True
            return
        events.append("serve_cleanup_pending")
        raise CleanupPendingError("already_stopped_with_pending_cleanup")

    class RetainedWait(BaseException):
        pass

    def retain_wait():
        assert host._retained_hosts == [(runtime, peer, connection, owner, None)]
        events.append("retained_wait")
        raise RetainedWait

    def open_process(access, inherit, pid):
        assert (access, inherit, pid) == (0x101000, False, 42)
        return 77

    def close_handle(handle):
        assert handle == 77
        events.append("gui_handle_close")
        return True

    monkeypatch.setattr(host, "require_activation", lambda: None)
    monkeypatch.setattr(host.sys, "frozen", True, raising=False)
    monkeypatch.setattr(host.sys, "executable", str(runtime.executable))
    monkeypatch.setattr(host, "ProtectedRuntime", lambda: runtime)
    monkeypatch.setattr(
        host, "_api", lambda: SimpleNamespace(OpenProcess=open_process, CloseHandle=close_handle)
    )
    monkeypatch.setattr(host, "_fixed_environment", lambda _: {"fixed": "environment"})
    monkeypatch.setattr(host, "os", SimpleNamespace(environ={}))
    monkeypatch.setattr(host, "ProtectionPeer", lambda *a, **kw: peer)
    monkeypatch.setattr(host.LocalPipe, "connect", lambda *a, **kw: connection)
    monkeypatch.setattr(host, "ProtectionOwner", lambda *a: owner)
    monkeypatch.setattr(host, "serve", serve)
    monkeypatch.setattr(host, "_confirm_cleanup_retry", confirm, raising=False)
    monkeypatch.setattr(
        host, "threading", SimpleNamespace(Event=lambda: SimpleNamespace(wait=retain_wait))
    )
    monkeypatch.setattr(host, "_retained_hosts", [])

    def run():
        return host.main(
            [
                "--endpoint",
                r"\\.\pipe\GazeMouse-local-probe-" + SESSION,
                "--gui-pid",
                "42",
                "--session",
                SESSION,
            ]
        )

    return SimpleNamespace(
        events=events,
        decisions=decisions,
        faults=faults,
        owner=owner,
        run=run,
        RetainedWait=RetainedWait,
    )


def test_disconnected_helper_retries_only_after_confirmation_and_then_releases_its_runtime(
    disconnected_host,
):
    model = disconnected_host
    model.decisions.append(True)
    with pytest.raises(CleanupPendingError):
        model.run()
    assert model.events == [
        "runtime_open",
        "gui_handle_close",
        "serve_cleanup_pending",
        "confirm",
        "retry",
        "pipe_close",
        "peer_close",
        "runtime_close",
    ]
    assert model.owner.cleanup_complete and host._retained_hosts == []


def test_successful_original_cleanup_never_displays_a_confirmation(disconnected_host):
    model = disconnected_host
    model.faults["already_clean"] = True
    assert model.run() == 0
    assert model.events == [
        "runtime_open",
        "gui_handle_close",
        "serve_cleanup_complete",
        "pipe_close",
        "peer_close",
        "runtime_close",
    ]
    assert not model.decisions and host._retained_hosts == []


@pytest.mark.parametrize("failure", [None, CleanupPendingError("pending"), RuntimeError("review")])
def test_cancel_or_unrecoverable_cleanup_keeps_original_owner_and_all_leases(
    disconnected_host, failure
):
    model = disconnected_host
    if failure is None:
        model.decisions.append(False)
    else:
        model.decisions.extend([True, False])
        model.faults["retry"] = failure
    with pytest.raises(model.RetainedWait):
        model.run()
    assert model.events == [
        "runtime_open",
        "gui_handle_close",
        "serve_cleanup_pending",
        "confirm",
        *([] if failure is None else ["retry"]),
        *(["confirm"] if isinstance(failure, CleanupPendingError) else []),
        "retained_wait",
    ]
    assert not model.owner.cleanup_complete


def test_confirmation_failure_never_retries_or_releases_native_owners(disconnected_host):
    model = disconnected_host
    model.decisions.append(RuntimeError("confirmation_failed"))
    with pytest.raises(model.RetainedWait):
        model.run()
    assert model.events == [
        "runtime_open",
        "gui_handle_close",
        "serve_cleanup_pending",
        "confirm",
        "retained_wait",
    ]
    assert not model.owner.cleanup_complete
