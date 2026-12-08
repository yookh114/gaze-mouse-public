import ctypes as c
from ctypes import wintypes as w
from types import SimpleNamespace

import pytest

from gaze_mouse import windows_isolation
from gaze_mouse.windows_isolation import AppContainerPolicy, IsolationError

SID = "S-1-15-2-123-456-789-123-456-789-123"


@pytest.fixture
def native_policy(monkeypatch):
    events = []
    state = {"fault": None}

    def convert(text, pointer):
        assert text == SID
        if state["fault"] == "convert":
            return False
        pointer._obj.value = 123
        events.append("sid_allocated")
        return True

    def update(attributes, flags, kind, value, size, previous, returned):
        assert kind == 0x20009 and flags == 0 and previous is returned is None
        assert size == c.sizeof(windows_isolation.SecurityCapabilities)
        capability = value._obj
        assert capability.sid == 123 and capability.count == capability.reserved == 0
        assert capability.capabilities is None
        events.append("bound_zero_capabilities")
        return state["fault"] != "bind"

    def open_token(process, access, token):
        assert process == 100 and access == 8
        if state["fault"] == "open":
            return False
        token._obj.value = 200
        events.append("token_opened")
        return True

    def information(token, kind, buffer, capacity, size):
        assert token.value == 200 and kind in (29, 30, 31)
        required = c.sizeof(c.c_void_p) + 40 if kind == 31 else 4
        size._obj.value = required
        if buffer is None:
            if state["fault"] == "oversize":
                size._obj.value = 65537
            elif state["fault"] == "undersize":
                size._obj.value = 0
            c.set_last_error(122)
            return False
        assert capacity == required
        if state["fault"] == "read":
            return False
        if state["fault"] == "returned_size":
            size._obj.value = required + 1
        if kind == 29:
            w.DWORD.from_buffer(buffer).value = 0 if state["fault"] == "not_container" else 1
        elif kind == 30:
            w.DWORD.from_buffer(buffer).value = 1 if state["fault"] == "capability" else 0
        else:
            pointer = c.addressof(buffer) + c.sizeof(c.c_void_p)
            header = bytes([1, 8, 0, 0, 0, 0, 0, 15]) + b"\0" * 32
            c.memmove(pointer, header, len(header))
            if state["fault"] == "null_sid":
                pointer = None
            elif state["fault"] == "external_sid":
                pointer = 123
            elif state["fault"] == "truncated_sid":
                size._obj.value -= 1
            c.c_void_p.from_buffer(buffer).value = pointer
        events.append(("token_read", kind))
        return True

    def close(token):
        assert token.value == 200
        events.append("token_closed")
        return state["fault"] != "close"

    security = SimpleNamespace(
        ConvertStringSidToSidW=convert,
        IsValidSid=lambda pointer: state["fault"] != "invalid_sid",
        EqualSid=lambda actual, expected: expected == 123 and state["fault"] != "mismatch",
        OpenProcessToken=open_token,
        GetTokenInformation=information,
    )
    kernel = SimpleNamespace(
        UpdateProcThreadAttribute=update,
        LocalFree=lambda pointer: events.append("sid_freed") or None,
        CloseHandle=close,
    )
    monkeypatch.setattr(windows_isolation, "_security", lambda: security)
    monkeypatch.setattr(windows_isolation, "_verify_no_loopback_exemption", lambda *args: None)
    return events, state, kernel


def test_policy_checks_container_capabilities_and_identity_and_frees_resources(native_policy):
    events, _, kernel = native_policy
    with AppContainerPolicy(SID).bind_startup(999, kernel) as bound:
        bound.verify(100)
    assert events == [
        "sid_allocated",
        "bound_zero_capabilities",
        "token_opened",
        ("token_read", 29),
        ("token_read", 30),
        ("token_read", 31),
        "token_closed",
        "sid_freed",
    ]


@pytest.mark.parametrize(
    "fault", [None, "mismatch", "not_container", "capability", "open", "close"]
)
def test_held_process_reverification_checks_loopback_and_token_without_startup_changes(
    native_policy, monkeypatch, fault
):
    events, state, kernel = native_policy
    state["fault"] = fault
    monkeypatch.setattr(c, "WinDLL", lambda *args, **kwargs: kernel)
    monkeypatch.setattr(
        windows_isolation,
        "_verify_no_loopback_exemption",
        lambda *args: events.append("loopback_recheck"),
    )
    if fault is None:
        AppContainerPolicy(SID).verify_process(100)
    else:
        with pytest.raises(IsolationError):
            AppContainerPolicy(SID).verify_process(100)
    assert "bound_zero_capabilities" not in events
    assert (
        events.index("loopback_recheck") < events.index("token_opened")
        if fault != "open"
        else "token_opened" not in events
    )
    assert events[-1] == "sid_freed"


def test_loopback_check_failure_prevents_binding_and_releases_profile_sid(
    native_policy, monkeypatch
):
    events, _, kernel = native_policy

    def reject(security, sid):
        assert sid == 123
        events.append("loopback_rejected")
        raise IsolationError("appcontainer_loopback_exempt")

    monkeypatch.setattr(windows_isolation, "_verify_no_loopback_exemption", reject)
    with pytest.raises(IsolationError, match="appcontainer_loopback_exempt"):
        with AppContainerPolicy(SID).bind_startup(999, kernel):
            pytest.fail("An exempt profile must never be bound to a child")
    assert events == ["sid_allocated", "loopback_rejected", "sid_freed"]


def test_child_verifies_current_token_without_binding_or_granting_permissions(
    native_policy, monkeypatch
):
    events, _, kernel = native_policy
    kernel.GetCurrentProcess = lambda: 100
    monkeypatch.setattr(windows_isolation.c, "WinDLL", lambda name, **kwargs: kernel)
    AppContainerPolicy(SID).verify_current_process()
    assert events == [
        "sid_allocated",
        "token_opened",
        ("token_read", 29),
        ("token_read", 30),
        ("token_read", 31),
        "token_closed",
        "sid_freed",
    ]


@pytest.mark.parametrize(
    "fault",
    [
        "convert",
        "invalid_sid",
        "bind",
        "open",
        "oversize",
        "undersize",
        "read",
        "returned_size",
        "not_container",
        "capability",
        "null_sid",
        "external_sid",
        "truncated_sid",
        "mismatch",
        "close",
    ],
)
def test_policy_rejects_unverified_or_malformed_token_without_leaking_owned_resources(
    native_policy, fault
):
    events, state, kernel = native_policy
    state["fault"] = fault
    with pytest.raises(IsolationError):
        with AppContainerPolicy(SID).bind_startup(999, kernel) as bound:
            bound.verify(100)
    if "sid_allocated" in events:
        assert events[-1] == "sid_freed"
    if "token_opened" in events:
        assert events[-2] == "token_closed"


@pytest.mark.parametrize(
    "sid", [None, "BA", "S-1-5-18", "S-1-15-3-1", "S-1-15-2", "S-1-15-2-4294967296", "S-1-15-2-1\0"]
)
def test_only_appcontainer_sid_format_is_accepted(sid):
    with pytest.raises(ValueError, match="invalid_appcontainer_sid"):
        AppContainerPolicy(sid)
