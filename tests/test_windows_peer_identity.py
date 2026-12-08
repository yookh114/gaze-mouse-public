"""Primary-token query fixtures and native self/owned-peer checks, never elevation."""

import ctypes as c
import sys
from ctypes import wintypes as w
from dataclasses import replace
from types import SimpleNamespace

import pytest

from gaze_mouse import windows_local_pipe as pipe
from gaze_mouse import windows_peer_identity as peer
from gaze_mouse.windows_isolation import IsolationError, SidAndAttributes, TokenGroups


def sid(authority, *parts):
    return (
        bytes((1, len(parts)))
        + authority.to_bytes(6, "big")
        + b"".join(part.to_bytes(4, "little") for part in parts)
    )


USER, LOGON, LABEL, ADMIN = (
    sid(5, 21, 1, 2, 3, 1001),
    sid(5, 5, 10, 20),
    sid(16, 0x3000),
    sid(5, 32, 544),
)
IDENTITY = peer._Identity(USER, LOGON, 1, 0x3000, True, True, False)


def single(value, attributes=0):
    offset = c.sizeof(SidAndAttributes)
    buffer = c.create_string_buffer(offset + len(value))
    entry = SidAndAttributes.from_buffer(buffer)
    entry.sid, entry.attributes = c.addressof(buffer) + offset, attributes
    buffer[offset:] = value
    return buffer, len(buffer)


def groups(entries):
    end = TokenGroups.groups.offset + c.sizeof(SidAndAttributes) * len(entries)
    buffer = c.create_string_buffer(end + sum(len(value) for value, _ in entries))
    w.DWORD.from_buffer(buffer).value = len(entries)
    offset = end
    for index, (value, attributes) in enumerate(entries):
        entry = SidAndAttributes.from_buffer(
            buffer, TokenGroups.groups.offset + index * c.sizeof(SidAndAttributes)
        )
        entry.sid, entry.attributes = c.addressof(buffer) + offset, attributes
        buffer[offset : offset + len(value)] = value
        offset += len(value)
    return buffer, len(buffer)


@pytest.fixture
def query_model(monkeypatch):
    values = {8: 1, 12: 1, 20: 1, 29: 0}
    buffers = {
        1: single(USER),
        28: groups([(LOGON, 0xC0000000)]),
        25: single(LABEL, 0x20),
        2: groups([(sid(5, 4), 4), (ADMIN, 4)]),
    }
    calls = []
    faults = {}

    def opened(process, rights, output):
        assert (process, rights) == (7, 8)
        output._obj.value = None if faults.get("null") else 77
        return not faults.get("open")

    def query(token, kind, output, size, returned):
        # Fixed DWORD queries must not perform a zero-length sizing call.
        assert token.value == 77 and output is not None and size == 4
        calls.append(("scalar", kind))
        output._obj.value = values[kind]
        returned._obj.value = 8 if faults.get("scalar_size") else 4
        return not faults.get("scalar")

    def variable(security, token, kind, minimum):
        assert token.value == 77
        calls.append(("variable", kind))
        if faults.get("variable"):
            raise IsolationError("read_isolation_token_failed")
        assert buffers[kind][1] >= minimum
        return buffers[kind]

    security = SimpleNamespace(
        OpenProcessToken=opened,
        GetTokenInformation=query,
        IsValidSid=lambda pointer: not faults.get("invalid_sid"),
    )
    kernel = SimpleNamespace(
        CloseHandle=lambda handle: calls.append(("close", handle)) or not faults.get("close")
    )
    monkeypatch.setattr(peer, "_security", lambda: security)
    monkeypatch.setattr(peer, "_token_information", variable)
    monkeypatch.setattr(peer.c, "get_last_error", lambda: 5)
    return SimpleNamespace(
        values=values, buffers=buffers, calls=calls, faults=faults, kernel=kernel
    )


def test_complete_primary_token_identity_uses_query_only_and_closes_owned_token(query_model):
    assert peer._identity(query_model.kernel, 7) == IDENTITY
    assert query_model.calls == [
        ("scalar", 8),
        ("variable", 1),
        ("variable", 28),
        ("variable", 25),
        ("variable", 2),
        ("scalar", 12),
        ("scalar", 20),
        ("scalar", 29),
        ("close", 77),
    ]
    assert USER.hex() not in repr(IDENTITY) and "user=" not in repr(IDENTITY)


@pytest.mark.parametrize(
    "fault", ["open", "null", "scalar", "scalar_size", "variable", "invalid_sid"]
)
def test_native_query_and_capture_failures_never_become_identity_success(query_model, fault):
    query_model.faults[fault] = True
    with pytest.raises(pipe.LocalPipeError):
        peer._identity(query_model.kernel, 7)
    assert [call for call in query_model.calls if call[0] == "close"] == (
        [] if fault == "null" else [("close", 77)]
    )


@pytest.mark.parametrize(
    "fault",
    [
        "token_type",
        "user_pointer",
        "logon_count",
        "logon_flags",
        "logon_sid",
        "integrity_flags",
        "integrity_sid",
        "groups_count",
        "groups_pointer",
        "sid_subauthorities",
    ],
)
def test_malformed_native_buffers_are_rejected_before_unsafe_sid_reads(query_model, fault):
    if fault == "token_type":
        query_model.values[8] = 2
    elif fault == "user_pointer":
        SidAndAttributes.from_buffer(query_model.buffers[1][0]).sid = 1
    elif fault == "logon_count":
        query_model.buffers[28] = groups([(LOGON, 0xC0000000), (LOGON, 0xC0000000)])
    elif fault == "logon_flags":
        query_model.buffers[28] = groups([(LOGON, 4)])
    elif fault == "logon_sid":
        query_model.buffers[28] = groups([(sid(5, 4), 0xC0000000)])
    elif fault == "integrity_flags":
        query_model.buffers[25] = single(LABEL, 4)
    elif fault == "integrity_sid":
        query_model.buffers[25] = single(sid(5, 0x3000), 0x20)
    elif fault == "groups_count":
        w.DWORD.from_buffer(query_model.buffers[2][0]).value = 5000
    elif fault == "groups_pointer":
        buffer = query_model.buffers[2][0]
        SidAndAttributes.from_buffer(buffer, TokenGroups.groups.offset).sid = c.addressof(buffer)
    else:
        buffer = query_model.buffers[1][0]
        buffer[c.sizeof(SidAndAttributes) + 1] = 16
    with pytest.raises(pipe.LocalPipeError):
        peer._identity(query_model.kernel, 7)
    assert query_model.calls[-1] == ("close", 77)


@pytest.mark.parametrize(
    "attributes,administrator", [(4, True), (0, False), (16, False), (20, False)]
)
def test_administrator_deny_only_or_disabled_group_is_not_elevated_membership(
    query_model, attributes, administrator
):
    query_model.buffers[2] = groups([(ADMIN, attributes)])
    assert peer._identity(query_model.kernel, 7) == replace(IDENTITY, administrator=administrator)


def test_nonzero_appcontainer_flag_is_never_treated_as_noncontainer(query_model):
    query_model.values[29] = 2
    identity = peer._identity(query_model.kernel, 7)
    with pytest.raises(pipe.LocalPipeError, match="policy_rejected"):
        peer._eligible(identity, peer.PeerRequirement.PROBE)


@pytest.mark.parametrize("query_failure", [False, True])
def test_failed_token_close_retains_owner_until_explicit_cleanup_retry(query_model, query_failure):
    query_model.faults.update(close=True, variable=query_failure)
    try:
        with pytest.raises(peer.PeerTokenCleanupPending) as error:
            peer._identity(query_model.kernel, 7)
        owner = error.value.owner
        assert owner in peer._retained_tokens and owner._handle == 77
        query_model.faults["close"] = False
        owner.close()
        assert owner not in peer._retained_tokens and owner._handle is None
    finally:
        query_model.faults["close"] = False
        for owner in tuple(peer._retained_tokens):
            owner.close()


@pytest.fixture
def pinned_model(monkeypatch):
    model = SimpleNamespace(
        baseline=IDENTITY, current=IDENTITY, live=True, end_on_query=False, calls=[]
    )

    def duplicate(source, handle, target, output, rights, inherit, options):
        assert (source, handle, target, rights, inherit, options) == (-1, 7, -1, 0x101000, False, 0)
        model.calls.append("duplicate")
        output._obj.value = 11
        return True

    def times(handle, created, *args):
        created._obj.dwLowDateTime = 100
        return True

    kernel = SimpleNamespace(
        GetCurrentProcess=lambda: -1,
        DuplicateHandle=duplicate,
        GetProcessId=lambda handle: 42,
        GetProcessTimes=times,
        WaitForSingleObject=lambda *args: 258 if model.live else 0,
        CloseHandle=lambda handle: model.calls.append(("close", handle)) or True,
    )

    def identity(api, handle):
        assert api is kernel
        model.calls.append(("identity", handle))
        if handle == -1:
            return model.baseline
        if model.end_on_query:
            model.live = False
        return model.current

    monkeypatch.setattr(peer, "_api", lambda: kernel)
    monkeypatch.setattr(pipe, "_api", lambda: kernel)
    monkeypatch.setattr(peer, "_identity", identity)
    return model


@pytest.mark.parametrize("requirement", list(peer.PeerRequirement))
def test_token_pinned_peer_rechecks_token_on_every_pid_verification(pinned_model, requirement):
    with peer.TokenPinnedProcess(7, requirement=requirement) as process:
        process.verify(42)
        pinned_model.current = replace(IDENTITY, session=2)
        with pytest.raises(pipe.LocalPipeError, match="identity_mismatch"):
            process.verify(42)
    assert pinned_model.calls == [
        ("identity", -1),
        "duplicate",
        ("identity", -1),
        ("identity", 11),
        ("identity", -1),
        ("identity", 11),
        ("identity", -1),
        ("identity", 11),
        ("close", 11),
    ]


@pytest.mark.parametrize(
    "field,value",
    [
        ("user", sid(5, 21, 1002)),
        ("logon", sid(5, 5, 30, 40)),
        ("session", 2),
        ("integrity", 0x2000),
        ("elevated", False),
        ("administrator", False),
        ("app_container", True),
    ],
)
def test_same_pid_does_not_accept_different_user_logon_session_or_token_state(
    pinned_model, field, value
):
    pinned_model.current = replace(IDENTITY, **{field: value})
    with pytest.raises(pipe.LocalPipeError):
        peer.TokenPinnedProcess(7)
    assert pinned_model.calls[-1] == ("close", 11)


@pytest.mark.parametrize("field,value", [("integrity", 0x1000), ("app_container", True)])
def test_low_integrity_or_container_baseline_never_creates_peer_pin(pinned_model, field, value):
    pinned_model.baseline = replace(IDENTITY, **{field: value})
    with pytest.raises(pipe.LocalPipeError, match="policy_rejected"):
        peer.TokenPinnedProcess(7)
    assert pinned_model.calls == [("identity", -1)]


@pytest.mark.parametrize(
    "field,value", [("elevated", False), ("administrator", False), ("integrity", 0x2000)]
)
def test_recovery_role_requires_elevation_enabled_admin_and_high_integrity(
    pinned_model, field, value
):
    pinned_model.baseline = replace(IDENTITY, **{field: value})
    with pytest.raises(pipe.LocalPipeError, match="elevation_required"):
        peer.TokenPinnedProcess(7, requirement=peer.PeerRequirement.ELEVATED_RECOVERY)
    assert pinned_model.calls == [("identity", -1)]


def test_exit_during_token_query_is_not_successful_peer_verification(pinned_model):
    pinned_model.end_on_query = True
    with pytest.raises(pipe.LocalPipeError, match="peer_mismatch"):
        peer.TokenPinnedProcess(7)
    assert pinned_model.calls[-1] == ("close", 11)


def test_local_token_change_does_not_reuse_stale_policy_baseline(pinned_model):
    with peer.TokenPinnedProcess(7) as process:
        pinned_model.baseline = replace(IDENTITY, session=2)
        with pytest.raises(pipe.LocalPipeError, match="local_identity_changed"):
            process.verify(42)
    assert pinned_model.calls[-2:] == [("identity", -1), ("close", 11)]


def test_wrong_os_peer_pid_fails_before_any_additional_token_read(pinned_model):
    with peer.TokenPinnedProcess(7) as process:
        before = list(pinned_model.calls)
        with pytest.raises(pipe.LocalPipeError, match="peer_mismatch"):
            process.verify(99)
        assert pinned_model.calls == before


@pytest.mark.parametrize("handle", [None, 0, True, "7"])
def test_invalid_handle_rejected_before_any_native_lookup(monkeypatch, handle):
    monkeypatch.setattr(peer, "_api", lambda: pytest.fail("No native lookup"))
    with pytest.raises(ValueError, match="process_handle"):
        peer.TokenPinnedProcess(handle)


def test_invalid_requirement_rejected_before_any_native_lookup(monkeypatch):
    monkeypatch.setattr(peer, "_api", lambda: pytest.fail("No native lookup"))
    with pytest.raises(ValueError, match="requirement"):
        peer.TokenPinnedProcess(7, requirement=True)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows primary token query")
def test_native_self_pin_queries_primary_identity_without_elevation_or_settings():
    kernel = pipe._api()
    with peer.TokenPinnedProcess(kernel.GetCurrentProcess()) as process:
        process.verify(process.pid)
        name = pipe.new_endpoint()
        with pipe.LocalPipe.listen(name) as server:
            with pipe.LocalPipe.connect(name, process) as client:
                server.accept(process)
                client.write(b"123")
                assert server.read() == b"123"
    assert not peer._retained_tokens


MEDIUM = replace(IDENTITY, integrity=0x2000, elevated=False, administrator=False)


@pytest.mark.parametrize("role", list(peer.ProtectionRole))
def test_protection_pair_requires_opposite_privilege_roles_and_rechecks(pinned_model, role):
    pinned_model.baseline = MEDIUM if role is peer.ProtectionRole.GUI else IDENTITY
    pinned_model.current = IDENTITY if role is peer.ProtectionRole.GUI else MEDIUM
    with peer.ProtectionPeer(7, local_role=role) as process:
        process.verify(42)
        pinned_model.current = replace(pinned_model.current, session=2)
        with pytest.raises(pipe.LocalPipeError, match="interactive_identity_mismatch"):
            process.verify(42)
    assert pinned_model.calls[-1] == ("close", 11)


@pytest.mark.parametrize(
    "field,value",
    [
        ("user", sid(5, 21, 1002)),
        ("logon", sid(5, 5, 30, 40)),
        ("session", 2),
        ("integrity", 0x4000),
        ("elevated", False),
        ("administrator", False),
        ("app_container", True),
    ],
)
def test_protection_gui_rejects_other_admin_credentials_or_wrong_helper_token(
    pinned_model, field, value
):
    pinned_model.baseline = MEDIUM
    pinned_model.current = replace(IDENTITY, **{field: value})
    with pytest.raises(pipe.LocalPipeError):
        peer.ProtectionPeer(7, local_role=peer.ProtectionRole.GUI)
    assert pinned_model.calls[-1] == ("close", 11)


def test_protection_does_not_elevate_the_gui_or_accept_same_integrity_peer(pinned_model):
    with pytest.raises(pipe.LocalPipeError, match="gui_must_be_unelevated"):
        peer.ProtectionPeer(7, local_role=peer.ProtectionRole.GUI)
    assert pinned_model.calls == [("identity", -1)]
    pinned_model.baseline = pinned_model.current = MEDIUM
    with pytest.raises(pipe.LocalPipeError, match="elevation_required"):
        peer.ProtectionPeer(7, local_role=peer.ProtectionRole.GUI)


def test_protection_pin_rejects_local_token_change_and_exit_during_remote_query(pinned_model):
    pinned_model.baseline, pinned_model.current = MEDIUM, IDENTITY
    with peer.ProtectionPeer(7, local_role=peer.ProtectionRole.GUI) as process:
        pinned_model.baseline = IDENTITY
        with pytest.raises(pipe.LocalPipeError, match="local_identity_changed"):
            process.verify(42)
    pinned_model.baseline, pinned_model.live, pinned_model.end_on_query = MEDIUM, True, True
    with pytest.raises(pipe.LocalPipeError, match="peer_mismatch"):
        peer.ProtectionPeer(7, local_role=peer.ProtectionRole.GUI)
