import ctypes as c
from types import SimpleNamespace

import pytest

from gaze_mouse import windows_isolation
from gaze_mouse.windows_isolation import IsolationError, SidAndAttributes


@pytest.fixture
def native_config(monkeypatch):
    entries = (SidAndAttributes * 2)(SidAndAttributes(444, 0), SidAndAttributes(555, 0))
    state = {"code": 0, "count": 2, "array": True, "invalid_sid": None, "free_fail": None}
    events = []

    def query(count, pointer):
        events.append("query")
        count._obj.value = state["count"]
        if state["array"]:
            c.cast(pointer, c.POINTER(c.POINTER(SidAndAttributes)))[0] = entries
        return state["code"]

    def free(heap, flags, pointer):
        assert heap == 999 and flags == 0
        address = pointer.value if isinstance(pointer, c.c_void_p) else pointer
        events.append(("free", address))
        return address != state["free_fail"]

    kernel = SimpleNamespace(GetProcessHeap=lambda: 999, HeapFree=free)
    firewall = SimpleNamespace(NetworkIsolationGetAppContainerConfig=query)
    monkeypatch.setattr(
        windows_isolation.c,
        "WinDLL",
        lambda name, **kwargs: {"Firewallapi": firewall, "kernel32": kernel}[name],
    )
    security = SimpleNamespace(
        IsValidSid=lambda pointer: pointer != state["invalid_sid"],
        EqualSid=lambda actual, expected: actual == expected,
    )
    return SimpleNamespace(
        entries=entries, state=state, events=events, security=security, kernel=kernel
    )


def freed(config):
    return [event[1] for event in config.events if isinstance(event, tuple)]


def test_unrelated_exemptions_are_not_reported_or_changed_and_all_allocations_freed(native_config):
    config = native_config
    windows_isolation._verify_no_loopback_exemption(config.security, 123)
    assert config.events == [
        "query",
        ("free", 555),
        ("free", 444),
        ("free", c.addressof(config.entries)),
    ]


@pytest.mark.parametrize("sid", [444, 555])
def test_matching_profile_is_rejected_regardless_of_entry_position(native_config, sid):
    config = native_config
    with pytest.raises(IsolationError, match="appcontainer_loopback_exempt"):
        windows_isolation._verify_no_loopback_exemption(config.security, sid)
    assert freed(config) == [555, 444, c.addressof(config.entries)]


@pytest.mark.parametrize("allocated", [False, True])
def test_query_failure_is_not_an_empty_configuration_and_partial_allocations_are_freed(
    native_config, allocated
):
    config = native_config
    config.state.update(code=5, array=allocated, count=2 if allocated else 0)
    with pytest.raises(IsolationError, match="read_loopback_config_failed"):
        windows_isolation._verify_no_loopback_exemption(config.security, 123)
    assert freed(config) == ([555, 444, c.addressof(config.entries)] if allocated else [])


@pytest.mark.parametrize("allocated", [False, True])
def test_empty_configuration_accepts_profile_without_sid_dereference(native_config, allocated):
    config = native_config
    config.state.update(array=allocated, count=0)
    windows_isolation._verify_no_loopback_exemption(config.security, 123)
    assert freed(config) == ([c.addressof(config.entries)] if allocated else [])


def test_nonzero_count_without_array_is_rejected(native_config):
    config = native_config
    config.state["array"] = False
    with pytest.raises(IsolationError, match="invalid_loopback_config"):
        windows_isolation._verify_no_loopback_exemption(config.security, 123)
    assert not freed(config)


@pytest.mark.parametrize("sid", [0, 444])
def test_null_or_invalid_config_sid_rejects_and_still_frees_every_valid_allocation(
    native_config, sid
):
    config = native_config
    config.entries[0].sid = sid
    config.state["invalid_sid"] = sid
    with pytest.raises(IsolationError, match="invalid_loopback_config_sid"):
        windows_isolation._verify_no_loopback_exemption(config.security, 123)
    assert freed(config) == [555] + ([sid] if sid else []) + [c.addressof(config.entries)]


def test_free_failure_does_not_skip_remaining_allocations_or_report_success(native_config):
    config = native_config
    config.state["free_fail"] = 555
    with pytest.raises(IsolationError, match="free_loopback_config_failed"):
        windows_isolation._verify_no_loopback_exemption(config.security, 123)
    assert freed(config) == [555, 444, c.addressof(config.entries)]


def test_missing_process_heap_rejects_before_query(native_config):
    config = native_config
    config.kernel.GetProcessHeap = lambda: 0
    with pytest.raises(IsolationError, match="loopback_config_heap_unavailable"):
        windows_isolation._verify_no_loopback_exemption(config.security, 123)
    assert not config.events
