from pathlib import Path
from types import SimpleNamespace

import pytest

from gaze_mouse import windows_protection_launch as launch


@pytest.fixture
def model(monkeypatch):
    events, faults = [], {}
    runtime = SimpleNamespace(directory=Path("C:/Program Files/GazeMouse/Protection"))
    runtime.executable = runtime.directory / "GazeMouse-Protection.exe"
    runtime.open = lambda: events.append("runtime_open")
    runtime.supports_camera_preview = lambda: False
    runtime.close = lambda: events.append("runtime_close")
    connection = SimpleNamespace(
        accept=lambda peer, **kw: events.append("accept"), close=lambda: events.append("pipe_close")
    )

    def query(handle, flags, buffer, size):
        assert handle == 77 and flags == 0
        buffer.value = str(runtime.executable) if not faults.get("image") else "C:/evil.exe"
        return not faults.get("query")

    def execute(info):
        value = info._obj
        assert value.verb == "runas" and value.file == str(runtime.executable)
        assert value.directory == str(runtime.directory) and value.show == 0
        assert value.mask == 0x140 and "--session " + "a" * 32 in value.parameters
        events.append("uac")
        value.process = None if faults.get("cancel") else 77
        return not faults.get("cancel")

    kernel = SimpleNamespace(
        GetCurrentProcess=lambda: -1,
        QueryFullProcessImageNameW=query,
        WaitForSingleObject=lambda handle, timeout: (
            events.append("wait") or (258 if faults.get("wait") else 0)
        ),
        CloseHandle=lambda handle: events.append("handle_close") or not faults.get("close"),
    )
    monkeypatch.setattr(launch, "require_activation", lambda: None)
    monkeypatch.setattr(launch, "_api", lambda: kernel)
    monkeypatch.setattr(
        launch,
        "_identity",
        lambda *args: SimpleNamespace(
            app_container=False, integrity=0x2000, elevated=False, administrator=False
        ),
    )
    monkeypatch.setattr(launch, "ProtectedRuntime", lambda: runtime)
    monkeypatch.setattr(launch.LocalPipe, "listen", lambda *args, **kw: connection)
    monkeypatch.setattr(
        launch.c, "WinDLL", lambda *args, **kw: SimpleNamespace(ShellExecuteExW=execute)
    )
    monkeypatch.setattr(
        launch,
        "ProtectionPeer",
        lambda *args, **kw: SimpleNamespace(close=lambda: events.append("peer_close")),
    )
    owner = launch.ProtectionLaunch()
    yield SimpleNamespace(owner=owner, faults=faults, events=events)
    faults.clear()
    owner.close()
    assert owner not in launch._retained_launches


def test_fixed_launch_waits_for_helper_before_releasing_runtime(model):
    model.owner.start("a" * 32, elevation_consent=True)
    assert model.events == ["runtime_open", "uac", "accept"]
    model.owner.close()
    assert model.events == [
        "runtime_open",
        "uac",
        "accept",
        "pipe_close",
        "wait",
        "peer_close",
        "handle_close",
        "runtime_close",
    ]


@pytest.mark.parametrize("fault", ["cancel", "image", "query"])
def test_uac_cancellation_or_image_mismatch_never_accepts_pipe(model, fault):
    model.faults[fault] = True
    with pytest.raises(launch.ProtectionRuntimeError):
        model.owner.start("a" * 32, elevation_consent=True)
    assert "accept" not in model.events and model.events[-1] == "runtime_close"


@pytest.mark.parametrize("fault", ["wait", "close"])
def test_uncertain_helper_exit_or_close_keeps_runtime_and_exact_handle(model, fault):
    model.owner.start("a" * 32, elevation_consent=True)
    model.faults[fault] = True
    with pytest.raises(launch.ProtectionRuntimeError, match="pending|close_failed"):
        model.owner.close()
    assert model.owner in launch._retained_launches and model.owner._handle == 77
    assert "runtime_close" not in model.events
