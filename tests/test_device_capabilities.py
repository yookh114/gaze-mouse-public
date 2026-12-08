import ctypes as c
from ctypes import wintypes as w
from types import SimpleNamespace

import pytest

from gaze_mouse import windows_isolation
from gaze_mouse.windows_isolation import (
    WEBCAM_DEVICE_SID,
    AppContainerPolicy,
    DeviceAccess,
    IsolationError,
    SecurityCapabilities,
    SidAndAttributes,
    TokenGroups,
    device_capabilities,
)

SID = "S-1-15-2-123-456-789-123-456-789-123"


@pytest.fixture
def derived(monkeypatch):
    groups = (c.c_void_p * 1)(333)
    capabilities = (c.c_void_p * 1)(444)
    freed = []
    state = {"success": True, "name": None, "device_conversion": True}

    class Derive:
        def __call__(self, name, group_pointer, group_count, capability_pointer, capability_count):
            state["name"] = name
            c.cast(group_pointer, c.POINTER(c.c_void_p)).contents.value = c.addressof(groups)
            c.cast(capability_pointer, c.POINTER(c.c_void_p)).contents.value = c.addressof(
                capabilities
            )
            group_count._obj.value = capability_count._obj.value = 1
            return state["success"]

    class Convert:
        def __call__(self, text, pointer):
            assert text == WEBCAM_DEVICE_SID
            pointer._obj.value = 555
            return state["device_conversion"]

    monkeypatch.setattr(
        windows_isolation.c,
        "WinDLL",
        lambda name, **kwargs: SimpleNamespace(
            DeriveCapabilitySidsFromName=Derive(), ConvertStringSidToSidW=Convert()
        ),
    )
    kernel = SimpleNamespace(LocalFree=lambda pointer: freed.append(pointer.value) or None)
    return SimpleNamespace(
        kernel=kernel,
        freed=freed,
        state=state,
        allocations={333, 444, c.addressof(groups), c.addressof(capabilities)},
    )


def test_only_webcam_is_resolved_and_every_native_allocation_is_released(derived):
    with device_capabilities(DeviceAccess.WEBCAM, derived.kernel) as capabilities:
        assert derived.state["name"] == "webcam"
        assert [(item.sid, item.attributes) for item in capabilities] == [(444, 4), (555, 4)]
        assert not derived.freed
    assert set(derived.freed) == derived.allocations | {555} and len(derived.freed) == 5


def test_failed_derivation_releases_partial_allocations_without_downgrading(derived):
    derived.state["success"] = False
    with pytest.raises(IsolationError, match="derive_device_capability_failed"):
        with device_capabilities(DeviceAccess.WEBCAM, derived.kernel):
            pytest.fail("No weaker launch")
    assert set(derived.freed) == derived.allocations


def test_device_class_failure_releases_both_sid_sets_and_never_grants_name_only(derived):
    derived.state["device_conversion"] = False
    with pytest.raises(IsolationError, match="derive_webcam_device_class_failed"):
        with device_capabilities(DeviceAccess.WEBCAM, derived.kernel):
            pytest.fail("Missing device-class SID must not silently fall back")
    assert set(derived.freed) == derived.allocations | {555}


def test_no_device_does_not_resolve_or_allocate(derived):
    with device_capabilities(DeviceAccess.NONE, derived.kernel) as capabilities:
        assert capabilities is None
    assert derived.state["name"] is None and not derived.freed


@pytest.mark.parametrize("device", [True, "webcam", "internetClient", (), None])
def test_ambient_or_network_capability_requests_are_not_accepted(derived, device):
    with pytest.raises(ValueError, match="invalid_isolation_device_access"):
        AppContainerPolicy(SID, device=device)
    with pytest.raises(ValueError, match="invalid_isolation_device_access"):
        with device_capabilities(device, derived.kernel):
            pytest.fail("No native call")
    assert derived.state["name"] is None and not derived.freed


@pytest.fixture
def webcam_token(derived, monkeypatch):
    state = {"fault": None}
    events = []
    monkeypatch.setattr(windows_isolation, "_verify_no_loopback_exemption", lambda *args: None)

    def convert(text, pointer):
        assert text == SID
        pointer._obj.value = 123
        return True

    def open_token(process, access, pointer):
        pointer._obj.value = 200
        return True

    def information(token, kind, buffer, capacity, size):
        offset = TokenGroups.groups.offset + 2 * c.sizeof(SidAndAttributes)
        required = offset + 80 if kind == 30 else c.sizeof(c.c_void_p) + 40
        if kind == 29:
            required = 4
        size._obj.value = required
        if buffer is None:
            c.set_last_error(122)
            return False
        if kind == 29:
            w.DWORD.from_buffer(buffer).value = 1
            return True
        pointer = c.addressof(buffer) + (offset if kind == 30 else c.sizeof(c.c_void_p))
        c.memmove(pointer, bytes([1, 8, 0, 0, 0, 0, 0, 15]) + b"\0" * 32, 40)
        if kind == 30:
            w.DWORD.from_buffer(buffer).value = {
                "missing": 1,
                "extra": 3,
            }.get(state["fault"], 2)
            for index in range(2):
                address = pointer + index * 40
                marker = 1 - index if state["fault"] == "reversed" else index
                if state["fault"] == "duplicate":
                    marker = 0
                if state["fault"] == "wrong_device_sid" and index == 1:
                    marker = 2
                c.memmove(address, bytes([1, 8, 0, 0, 0, 0, 0, 15]) + bytes([marker]) * 32, 40)
                entry = SidAndAttributes.from_buffer(
                    buffer, TokenGroups.groups.offset + index * c.sizeof(SidAndAttributes)
                )
                entry.sid = 123 if state["fault"] == "external" else address
                entry.attributes = {"disabled": 0, "deny_only": 16}.get(state["fault"], 4)
                if state["fault"] == "disabled_device" and index == 1:
                    entry.attributes = 0
            if state["fault"] == "truncated":
                size._obj.value -= 1
        else:
            c.c_void_p.from_buffer(buffer).value = pointer
        return True

    security = SimpleNamespace(
        ConvertStringSidToSidW=convert,
        IsValidSid=lambda pointer: True,
        OpenProcessToken=open_token,
        GetTokenInformation=information,
        EqualSid=lambda actual, expected: (
            expected == 123
            or (
                state["fault"] != "wrong_sid"
                and expected == {b"\0": 444, b"\1": 555}.get(c.string_at(actual + 8, 1))
            )
        ),
    )

    def bind(attributes, flags, kind, pointer, size, previous, returned):
        value = pointer._obj
        assert kind == 0x20009 and size == c.sizeof(SecurityCapabilities)
        assert value.count == 2 and value.sid == 123
        entries = c.cast(value.capabilities, c.POINTER(SidAndAttributes))
        assert [(entries[i].sid, entries[i].attributes) for i in range(2)] == [(444, 4), (555, 4)]
        events.append("webcam_bound")
        return True

    derived.kernel.UpdateProcThreadAttribute = bind
    derived.kernel.CloseHandle = lambda token: events.append("token_closed") or True
    monkeypatch.setattr(windows_isolation, "_security", lambda: security)
    return derived.kernel, state, events


@pytest.mark.parametrize("order", [None, "reversed"])
def test_webcam_launch_verifies_actual_sid_and_enabled_capability_before_release(
    webcam_token, order
):
    kernel, state, events = webcam_token
    state["fault"] = order
    with AppContainerPolicy(SID, device=DeviceAccess.WEBCAM).bind_startup(999, kernel) as bound:
        bound.verify(100)
    assert events == ["webcam_bound", "token_closed"]


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "extra",
        "wrong_sid",
        "wrong_device_sid",
        "duplicate",
        "disabled",
        "disabled_device",
        "deny_only",
        "external",
        "truncated",
    ],
)
def test_unexpected_or_malformed_capability_never_passes_verification(webcam_token, fault):
    kernel, state, events = webcam_token
    state["fault"] = fault
    with pytest.raises(IsolationError):
        with AppContainerPolicy(SID, device=DeviceAccess.WEBCAM).bind_startup(999, kernel) as bound:
            bound.verify(100)
    assert events == ["webcam_bound", "token_closed"]
