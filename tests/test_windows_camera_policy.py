"""Run the WFP adapter against owned ctypes objects only, never the Windows engine."""

import ctypes as c
import threading
from types import SimpleNamespace
from uuid import UUID

import pytest

from gaze_mouse import windows_camera_policy as policy
from gaze_mouse.camera_network_policy_design import PolicyLifetime, TemporaryPolicyPreparation
from gaze_mouse.camera_policy_journal import JournalPhase, ProtectedPolicyJournal
from gaze_mouse.windows_isolation import AppContainerPolicy
from gaze_mouse.windows_policy_types import Filter, Guid, Sublayer
from gaze_mouse.windows_process import CameraLaunchMode, WindowsCameraProcess

PROFILE = AppContainerPolicy("S-1-15-2-11-22-33-44-55-66-77")


class JournalModel:
    def __init__(self, events):
        self.events = events
        self.failure = None
        self.plans, self.bindings = [], []

    def planned(self, plan):
        self.events.append("journal_plan")
        if self.failure == "plan":
            raise OSError("journal_plan_failed")
        self.plans.append(plan)

    def before_commit(self, plan, records):
        self.events.append("journal_precommit")
        assert plan in self.plans
        if self.failure == "commit":
            raise OSError("journal_commit_failed")
        self.bindings.append(records)

    def completed(self, plan):
        self.events.append("journal_complete")
        assert plan in self.plans
        if self.failure == "complete":
            raise OSError("journal_complete_failed")


class NativeApiModel:
    def __init__(self, events):
        self.events = events
        self.filters, self.sublayers = {}, {}
        self.original = None
        self.failure = None
        self.freed = []
        self.next_id = 100
        self.sublayer_requests = []
        self.filter_requests = []

    def result(self, operation):
        self.events.append(operation)
        return 5 if self.failure == operation else 0

    def FwpmEngineOpen0(self, server, auth, identity, session, handle):
        assert server is identity is None and auth == 10
        assert session._obj.transaction_timeout == 500
        assert session._obj.process_id == session._obj.kernel_mode == 0
        assert not session._obj.sid and not session._obj.username
        self.session_flags = session._obj.flags
        status = self.result("open")
        if status == 0:
            handle._obj.value = 123
        return status

    def FwpmEngineClose0(self, handle):
        assert handle.value == 123 and self.original is None
        status = self.result("close")
        if status == 0 and self.session_flags == 1:
            self.filters.clear()
            self.sublayers.clear()
        return status

    def FwpmTransactionBegin0(self, handle, flags):
        assert handle.value == 123 and flags == 0 and self.original is None
        status = self.result("begin")
        if status == 0:
            self.original = dict(self.filters), dict(self.sublayers)
        return status

    def FwpmTransactionCommit0(self, handle):
        assert handle.value == 123 and self.original is not None
        status = self.result("commit")
        if status == 0 or self.failure == "commit_ack_lost":
            self.original = None
        return 1726 if self.failure == "commit_ack_lost" else status

    def FwpmTransactionAbort0(self, handle):
        assert handle.value == 123
        status = self.result("abort")
        if status:
            return status
        if self.original is None:
            return policy.NO_TRANSACTION
        self.filters, self.sublayers = self.original
        self.original = None
        return 0

    def FwpmSubLayerAdd0(self, handle, layer, security):
        assert handle.value == 123 and self.original is not None and security is None
        status = self.result("add_sublayer")
        if status == 0:
            # Reproduce the observed maximum-weight readback, not a universal
            # Windows rule. Retain the request's backing pointers separately.
            self.sublayer_requests.append(layer._obj)
            stored = Sublayer.from_buffer_copy(bytes(layer._obj))
            if stored.weight == 0xFFFF:
                stored.weight = 0xFFFE
            self.sublayers[stored.key.uuid()] = stored
        return status

    def FwpmSubLayerGetByKey0(self, handle, key, returned):
        assert handle.value == 123
        status = self.result("read_sublayer")
        if status:
            return status
        layer = self.sublayers.get(key._obj.uuid())
        if layer is None:
            return policy.SUBLAYER_NOT_FOUND
        c.cast(returned, c.POINTER(c.POINTER(Sublayer)))[0] = c.pointer(layer)
        return 0

    def FwpmSubLayerDeleteByKey0(self, handle, key):
        assert handle.value == 123 and self.original is not None
        status = self.result("delete_sublayer")
        if status == 0:
            del self.sublayers[key._obj.uuid()]
        return status

    def FwpmFilterAdd0(self, handle, item, security, returned):
        assert handle.value == 123 and self.original is not None and security is None
        status = self.result("add_filter")
        if status:
            return status
        request = item._obj
        assert request.flags in (0, 0x40) and not request.provider
        assert request.condition_count == 1 and request.conditions[0].value.type == 13
        assert request.action.type == 0x1001 and request.weight.type == 0
        assert (
            c.string_at(request.conditions[0].value.pointer, 8)
            == b"\x01\x08\x00\x00\x00\x00\x00\x0f"
        )
        # Model the built-in ALE context restriction, independently of the
        # adapter. Random ownership metadata is not a valid operation context.
        if request.context.raw != 0:
            return 0x8032002E  # FWP_E_CONTEXT_INCOMPATIBLE_WITH_LAYER.
        self.filter_requests.append(request)
        native = Filter.from_buffer_copy(bytes(request))
        # Reproduce indexing observed in the approved Windows trial, while
        # retaining request backing memory without mutating the caller's input.
        native.flags |= 0x40
        self.next_id += 1
        native.identifier = self.next_id
        self.filters[native.key.uuid()] = native
        returned._obj.value = self.next_id
        return 0

    def _return_filter(self, native, returned):
        if native is None:
            return policy.FILTER_NOT_FOUND
        c.cast(returned, c.POINTER(c.POINTER(Filter)))[0] = c.pointer(native)
        return 0

    def FwpmFilterGetById0(self, handle, identifier, returned):
        assert handle.value == 123
        status = self.result("read_filter")
        if status:
            return status
        return self._return_filter(
            next((item for item in self.filters.values() if item.identifier == identifier), None),
            returned,
        )

    def FwpmFilterGetByKey0(self, handle, key, returned):
        assert handle.value == 123
        status = self.result("read_filter_key")
        return status or self._return_filter(self.filters.get(key._obj.uuid()), returned)

    def FwpmFilterDeleteByKey0(self, handle, key):
        assert handle.value == 123 and self.original is not None
        status = self.result("delete_filter")
        if status == 0:
            del self.filters[key._obj.uuid()]
        return status

    def FwpmFreeMemory0(self, pointer):
        address = pointer._obj.value
        assert address is not None
        self.freed.append(address)
        self.events.append("free")
        pointer._obj.value = None


class WorkerModel:
    def __init__(self, events):
        self.events = events

    def verify_suspended(self, profile):
        assert profile == PROFILE
        self.events.append("verify_worker")

    def stop_and_wait(self):
        self.events.append("stop_worker")


@pytest.fixture
def native_model(monkeypatch):
    monkeypatch.setattr(
        c, "WinDLL", lambda *a, **kw: pytest.fail("No real DLL permitted"), raising=False
    )
    events = []
    api, journal = NativeApiModel(events), JournalModel(events)
    plan = policy.OwnershipPlan(PROFILE, PolicyLifetime.NONPERSISTENT)
    engine = policy.WindowsCameraPolicy(plan, journal, api=api)
    lease = TemporaryPolicyPreparation(
        PROFILE, engine, WorkerModel(events), lifetime=PolicyLifetime.NONPERSISTENT
    )
    return lease, engine, api, journal, events


def test_native_factory_cannot_load_or_activate_windows_api(native_model, monkeypatch):
    monkeypatch.setattr(policy, "NATIVE_POLICY_ACTIVATION_BLOCK", "explicit-test-block")
    _, engine, api, journal, events = native_model
    with pytest.raises(policy.CameraPolicyError, match="native_camera_policy_activation_blocked"):
        policy.native_camera_policy(engine.plan, journal)
    assert events == [] and not api.filters and not api.sublayers


def test_ale_block_context_is_neutral_and_full_ownership_nonce_is_preserved(native_model):
    lease, engine, api, _, _ = native_model
    lease.prepare()
    expected_tag = b"gaze-camera-policy-v1\0" + engine.plan.session.bytes
    assert len(api.filters) == 4
    assert [request.flags for request in api.filter_requests] == [0x40] * 4
    for native in api.filters.values():
        assert native.flags == 0x40
        assert native.context.raw == 0
        assert c.string_at(native.data.data, native.data.size) == expected_tag
    assert len(engine.read_filters(tuple(engine._records))) == 4
    lease.close()
    assert not api.filters and not api.sublayers and engine._closed


@pytest.mark.parametrize("field", ["key", "flags", "provider", "weight", "tag_size", "tag_content"])
def test_sublayer_mismatch_preserves_each_check_and_copies_anonymous_snapshot(native_model, field):
    lease, engine, api, _, events = native_model
    lease.prepare()
    native = api.sublayers[engine.plan.sublayer]
    backup = bytes(native)
    expected = {
        "key_matches": True,
        "flags": 0,
        "provider_present": False,
        "weight": 0xFFFE,
        "tag_size": len(engine._tag_bytes),
        "tag_matches": True,
    }
    if field == "key":
        native.key = Guid.from_uuid(UUID(int=999))
        expected["key_matches"] = False
    elif field == "flags":
        native.flags = 0x10000
        expected["flags"] = 0x10000
    elif field == "provider":
        provider = Guid.from_uuid(UUID(int=999))
        native.provider = c.pointer(provider)
        expected["provider_present"] = True
    elif field == "weight":
        native.weight = 12
        expected["weight"] = 12
    elif field == "tag_size":
        native.data.size -= 1
        expected["tag_size"] -= 1
        expected["tag_matches"] = False
    else:
        changed = bytearray(engine._tag_bytes)
        changed[-1] ^= 1
        tag = (c.c_ubyte * len(changed)).from_buffer_copy(changed)
        native.data = policy.Blob(len(changed), tag)
        expected["tag_matches"] = False
    try:
        with pytest.raises(policy.CameraPolicyError) as error:
            engine.read_filters(tuple(engine._records))
        snapshot = error.value.readback
        assert snapshot == policy.SublayerReadback(**expected)
        assert snapshot.mismatched_fields == ("tag" if field.startswith("tag_") else field,)
        assert "delete_filter" not in events and "delete_sublayer" not in events
        assert str(engine.plan.sublayer) not in repr(
            snapshot
        ) and engine.plan.profile.sid not in repr(snapshot)
    finally:
        c.memmove(c.addressof(native), backup, len(backup))
    # Scalar snapshot survives release/restoration without retaining native data.
    assert snapshot == policy.SublayerReadback(**expected)
    lease.close()
    assert not api.filters and not api.sublayers and engine._closed


@pytest.mark.parametrize("weight", [0, 0xFFFD, 0xFFFF])
def test_other_sublayer_weights_remain_rejected_before_owned_deletion(native_model, weight):
    lease, engine, api, _, events = native_model
    lease.prepare()
    native = api.sublayers[engine.plan.sublayer]
    original_weight = native.weight
    native.weight = weight
    try:
        with pytest.raises(policy.CameraPolicyError) as error:
            engine.read_filters(tuple(engine._records))
        assert str(error.value) == "camera_policy_sublayer_ownership_mismatch"
        assert error.value.readback == policy.SublayerReadback(
            key_matches=True,
            flags=0,
            provider_present=False,
            weight=weight,
            tag_size=len(engine._tag_bytes),
            tag_matches=True,
        )
        assert error.value.readback.mismatched_fields == ("weight",)
        assert "delete_filter" not in events and "delete_sublayer" not in events
    finally:
        native.weight = original_weight
    lease.close()
    assert not api.filters and not api.sublayers and engine._closed


def test_real_adapter_logic_with_model_api_has_exact_ownership_and_cleanup_order(native_model):
    lease, engine, api, journal, events = native_model
    lease.prepare()
    assert api.session_flags == 0 and len(api.filters) == 4 and len(api.sublayers) == 1
    assert [request.weight for request in api.sublayer_requests] == [0xFFFE]
    assert api.sublayers[engine.plan.sublayer].weight == 0xFFFE
    assert {item.key.uuid() for item in api.filters.values()} == set(engine.plan.filters)
    assert {item.layer.uuid() for item in api.filters.values()} == set(policy.LAYERS.values())
    assert events.index("journal_plan") < events.index("open") < events.index("add_sublayer")
    assert events.index("journal_precommit") < events.index("commit")
    assert len(journal.bindings[0]) == 4
    assert (
        not lease.report()["camera_capture_authorized"]
        and not lease.report()["network_privacy_verified"]
    )
    lease.close()
    assert (
        events.index("stop_worker")
        < events.index("delete_filter")
        < events.index("delete_sublayer")
        < events.index("journal_complete")
        < events.index("close")
    )
    assert not api.filters and not api.sublayers and engine._closed
    count = len(events)
    lease.close()
    assert len(events) == count


@pytest.mark.parametrize(
    "operation", ["open", "begin", "read_sublayer", "add_sublayer", "add_filter", "commit"]
)
def test_native_preparation_error_is_visible_and_retains_any_uncertain_cleanup(
    native_model, operation
):
    lease, engine, api, _, _ = native_model
    api.failure = operation
    with pytest.raises((policy.CameraPolicyError, ExceptionGroup)):
        lease.prepare()
    api.failure = None
    lease.close()
    assert not api.filters and not api.sublayers and engine._closed


@pytest.mark.parametrize(
    "operation",
    [
        "read_filter",
        "read_filter_key",
        "delete_filter",
        "delete_sublayer",
        "close",
        "abort",
        "begin",
        "commit",
    ],
)
def test_native_cleanup_failure_is_not_a_success_and_explicit_retry_finishes(
    native_model, operation
):
    lease, engine, api, _, _ = native_model
    lease.prepare()
    if operation == "abort":
        engine.begin()
        lease._transaction_pending = True
    api.failure = operation
    with pytest.raises(ExceptionGroup):
        lease.close()
    assert not engine._closed and engine._handle.value == 123
    api.failure = None
    lease.close()
    assert engine._closed and not api.filters and not api.sublayers


def test_uncertain_commit_reply_still_cleans_committed_static_filters(native_model):
    lease, engine, api, _, _ = native_model
    api.failure = "commit_ack_lost"
    with pytest.raises(ExceptionGroup):
        lease.prepare()
    api.failure = None
    lease.close()
    assert not api.filters and not api.sublayers and engine._closed


@pytest.mark.parametrize("stage", ["plan", "commit", "complete"])
def test_journal_failure_prevents_next_native_action_and_can_be_retried_for_cleanup(
    native_model, stage
):
    lease, engine, api, journal, events = native_model
    if stage == "complete":
        lease.prepare()
    journal.failure = stage
    with pytest.raises((OSError, ExceptionGroup)):
        lease.close() if stage == "complete" else lease.prepare()
    if stage == "plan":
        assert "open" not in events
    elif stage == "commit":
        assert "commit" not in events
    else:
        assert "close" not in events
    journal.failure = None
    lease.close()
    assert not api.filters and not api.sublayers and engine._closed


@pytest.mark.parametrize(
    "field",
    [
        "key",
        "identifier",
        "flags",
        "provider",
        "layer",
        "sublayer",
        "weight",
        "condition_count",
        "conditions",
        "action",
        "context",
        "tag",
        "tag_content",
    ],
)
def test_changed_native_filter_is_rejected_and_copies_complete_anonymous_snapshot(
    native_model, monkeypatch, field
):
    lease, engine, api, _, events = native_model
    lease.prepare()
    native = api.filters[engine.plan.filters[0]]
    backup = bytes(native)
    original_read = api.FwpmFilterGetById0
    identifier = native.identifier
    expected = {
        "key_matches": True,
        "identifier_matches": True,
        "flags": 0x40,
        "provider_present": False,
        "tag_size": len(engine._tag_bytes),
        "tag_matches": True,
        "layer_matches": True,
        "sublayer_matches": True,
        "weight_type": 0,
        "action_type": 0x1001,
        "condition_count": 1,
        "conditions_present": True,
        "context_neutral": True,
    }
    mismatch = field
    if field in ("key", "layer", "sublayer"):
        setattr(native, field, Guid.from_uuid(UUID(int=1)))
        expected[field + "_matches"] = False
    elif field == "identifier":

        def changed_identifier(handle, requested, returned):
            status = original_read(handle, requested, returned)
            if status == 0:
                native.identifier ^= 1
            return status

        monkeypatch.setattr(api, "FwpmFilterGetById0", changed_identifier)
        expected["identifier_matches"] = False
    elif field == "flags":
        native.flags = 0x10000
        expected["flags"] = 0x10000
    elif field == "provider":
        provider = Guid.from_uuid(UUID(int=999))
        native.provider = c.pointer(provider)
        expected["provider_present"] = True
    elif field == "weight":
        native.weight.type = 2
        expected["weight_type"] = 2
        mismatch = "weight_type"
    elif field == "condition_count":
        native.condition_count = 2
        expected["condition_count"] = 2
    elif field == "conditions":
        native.conditions = None
        expected["conditions_present"] = False
    elif field == "action":
        native.action.type = 0x1002
        expected["action_type"] = 0x1002
        mismatch = "action_type"
    elif field == "context":
        native.context.raw ^= 1
        expected["context_neutral"] = False
    elif field == "tag_content":
        changed = bytearray(c.string_at(native.data.data, native.data.size))
        changed[-1] ^= 1
        changed_tag = (c.c_ubyte * len(changed)).from_buffer_copy(changed)
        native.data = policy.Blob(len(changed), changed_tag)
        expected["tag_matches"] = False
        mismatch = "tag"
    else:
        native.data.size += 1
        expected["tag_size"] += 1
        expected["tag_matches"] = False
    try:
        before = len(api.freed)
        with pytest.raises(policy.CameraPolicyError, match="ownership_mismatch") as error:
            engine.read_filters((identifier,))
        snapshot = error.value.readback
        assert snapshot == policy.FilterReadback(**expected)
        assert snapshot.mismatched_fields == (mismatch,)
        assert len(api.freed) == before + 2 and "delete_filter" not in events
        assert str(engine.plan.filters[0]) not in repr(snapshot)
        assert engine.plan.profile.sid not in repr(snapshot)
        assert engine.plan.session.hex not in repr(snapshot)
    finally:
        c.memmove(c.addressof(native), backup, len(backup))
        monkeypatch.setattr(api, "FwpmFilterGetById0", original_read)
    assert snapshot == policy.FilterReadback(**expected)
    lease.close()


@pytest.mark.parametrize(
    "field", ["key", "match", "type", "sid_null", "sid_header", "sid_identity"]
)
def test_wrong_native_sid_or_condition_is_not_accepted_as_target_scope(native_model, field):
    lease, engine, api, _, events = native_model
    lease.prepare()
    native = api.filters[engine.plan.filters[0]]
    condition = native.conditions[0]
    backup = bytes(condition)
    if field == "key":
        condition.key = Guid.from_uuid(UUID(int=1))
    elif field == "match":
        condition.match = 1
    elif field == "type":
        condition.value.type = 12
    elif field == "sid_null":
        condition.value.pointer = None
    else:
        altered = bytearray(engine._sid_bytes)
        altered[1 if field == "sid_header" else 39] ^= 1
        held_sid = c.create_string_buffer(bytes(altered))
        condition.value.pointer = c.addressof(held_sid)
    try:
        before = len(api.freed)
        with pytest.raises(policy.CameraPolicyError, match="condition_mismatch"):
            engine.read_filters((native.identifier,))
        assert len(api.freed) == before + 2 and "delete_filter" not in events
    finally:
        c.memmove(c.addressof(condition), backup, len(backup))
    lease.close()


@pytest.mark.parametrize(
    "flags", [0, 0x01, 0x20, 0x41, 0x42, 0x44, 0x48, 0x50, 0x60, 0x80, 0x10040]
)
def test_unexpected_filter_flags_never_authorize_owned_deletion(native_model, flags):
    lease, engine, api, _, events = native_model
    lease.prepare()
    native = api.filters[engine.plan.filters[0]]
    original_flags = native.flags
    record = engine._records[native.identifier]
    native.flags = flags
    engine.begin()
    try:
        with pytest.raises(policy.CameraPolicyError) as error:
            engine.delete_filter(record)
        assert str(error.value) == "camera_policy_filter_ownership_mismatch"
        assert error.value.readback == policy.FilterReadback(
            key_matches=True,
            identifier_matches=True,
            flags=flags,
            provider_present=False,
            tag_size=len(engine._tag_bytes),
            tag_matches=True,
            layer_matches=True,
            sublayer_matches=True,
            weight_type=0,
            action_type=0x1001,
            condition_count=1,
            conditions_present=True,
            context_neutral=True,
        )
        assert error.value.readback.mismatched_fields == ("flags",)
        assert "delete_filter" not in events and len(api.filters) == 4
        assert not engine._closed and engine._transaction
    finally:
        native.flags = original_flags
        engine.abort()
    lease.close()
    assert not api.filters and not api.sublayers and engine._closed


def test_adapter_refuses_foreign_ids_layers_lifetimes_and_unsafe_static_close(native_model):
    lease, engine, api, _, events = native_model
    with pytest.raises(policy.CameraPolicyError, match="lifetime_mismatch"):
        engine.open_dynamic()
    lease.prepare()
    with pytest.raises(policy.CameraPolicyError, match="read_scope_mismatch"):
        engine.read_filters((999,))
    with pytest.raises(policy.CameraPolicyError, match="filters_still_present"):
        engine.close()
    assert "close" not in events and len(api.filters) == 4
    lease.close()


def test_ownership_plan_is_narrow_and_immutable_not_a_user_or_all_packages_rule():
    with pytest.raises(ValueError):
        policy.OwnershipPlan(AppContainerPolicy("S-1-15-2-1"), PolicyLifetime.NONPERSISTENT)
    plan = policy.OwnershipPlan(PROFILE, PolicyLifetime.NONPERSISTENT)
    with pytest.raises(ValueError, match="ownership_keys"):
        policy.OwnershipPlan(PROFILE, PolicyLifetime.NONPERSISTENT, filters=(plan.session,) * 4)
    with pytest.raises(ValueError, match="ownership_keys"):
        policy.OwnershipPlan(PROFILE, PolicyLifetime.NONPERSISTENT, filters=list(plan.filters))
    assert PROFILE.sid not in repr(plan)


@pytest.mark.parametrize("activate", [False, True])
def test_preparation_connects_real_worker_owner_methods_to_real_policy_adapter_using_only_mocks(
    native_model, monkeypatch, activate
):
    _, engine, api, _, events = native_model
    state = {"stopped": False}

    class OwnedJobModel:
        def contains(self, handle):
            assert handle == 100
            events.append("owned_job_membership")
            return True

        def terminate(self):
            events.append("terminate_owned_job")
            state["stopped"] = True

        def wait_empty(self, timeout):
            assert state["stopped"] and timeout == 3
            events.append("whole_job_quiescent")

        def close(self):
            assert state["stopped"]
            events.append("close_owned_job")

    def exit_code(handle, result):
        assert handle == 100 and state["stopped"]
        result._obj.value = 0
        return True

    child = WindowsCameraProcess.__new__(WindowsCameraProcess)
    child._lock = threading.RLock()
    child._closed = child._job_quiescent = False
    child._launch_mode, child._isolation = CameraLaunchMode.SUSPENDED, PROFILE
    child._pending_thread, child._handle = 101, 100
    child._resume_requested = False
    child.isolation_verified, child.returncode = True, None
    child._job = OwnedJobModel()
    child._files = SimpleNamespace(close=lambda: events.append("close_worker_pipes"))
    child._kernel = SimpleNamespace(
        WaitForSingleObject=lambda *args: 0 if state["stopped"] else 258,
        GetExitCodeProcess=exit_code,
        ResumeThread=lambda handle: events.append("resume_owned_worker") or 1,
        CloseHandle=lambda handle: events.append("close_worker_handle") or True,
    )
    monkeypatch.setattr(
        AppContainerPolicy,
        "verify_process",
        lambda *args: events.append("held_worker_token_recheck"),
    )
    lease = TemporaryPolicyPreparation(
        PROFILE, engine, child, lifetime=PolicyLifetime.NONPERSISTENT
    )
    lease.prepare()
    assert child._pending_thread == 101 and child.poll() is None and len(api.filters) == 4
    assert events.index("held_worker_token_recheck") < events.index("add_filter")
    if activate:
        lease.activate()
        assert child._pending_thread is None and lease.report()["state"] == "active"
        assert events.index("commit") < events.index("resume_owned_worker")
        lease.check_health()
    lease.close()
    assert (
        events.index("whole_job_quiescent") < events.index("delete_filter") < events.index("close")
    )
    assert not api.filters and not api.sublayers
    child.close()
    assert child.closed and events.index("close") < events.index("close_owned_job")


def test_cleanup_preserves_unrelated_filter_and_sublayer_objects(native_model):
    lease, engine, api, _, _ = native_model
    foreign_filter, foreign_sublayer = Filter(), Sublayer()
    filter_key, sublayer_key = UUID(int=123), UUID(int=456)
    foreign_filter.key, foreign_filter.identifier = Guid.from_uuid(filter_key), 999
    foreign_sublayer.key = Guid.from_uuid(sublayer_key)
    api.filters[filter_key], api.sublayers[sublayer_key] = foreign_filter, foreign_sublayer
    lease.prepare()
    lease.close()
    assert api.filters == {filter_key: foreign_filter}
    assert api.sublayers == {sublayer_key: foreign_sublayer}
    assert engine._closed


def test_file_journal_is_flushed_before_every_model_commit_and_records_cleanup(
    native_model, tmp_path, monkeypatch
):
    _, engine, api, _, events = native_model
    # Reversible test codec only, not an encryption/privacy claim.
    codec = SimpleNamespace(
        protect=lambda data, context: bytes(value ^ 0xA5 for value in data),
        unprotect=lambda data, context: bytes(value ^ 0xA5 for value in data),
    )
    log = ProtectedPolicyJournal(tmp_path, codec)
    engine._journal = log
    original_open, original_commit = api.FwpmEngineOpen0, api.FwpmTransactionCommit0
    commits = []

    def open_engine(*args):
        assert log.read(engine.plan)[-1].phase is JournalPhase.PLANNED
        return original_open(*args)

    def commit(*args):
        entries = log.read(engine.plan)
        assert entries[-1].phase is JournalPhase.PRECOMMIT
        assert len(entries[-1].bindings) == 4
        commits.append(entries[-1].sequence)
        return original_commit(*args)

    monkeypatch.setattr(api, "FwpmEngineOpen0", open_engine)
    monkeypatch.setattr(api, "FwpmTransactionCommit0", commit)
    lease = TemporaryPolicyPreparation(
        PROFILE, engine, WorkerModel(events), lifetime=PolicyLifetime.NONPERSISTENT
    )
    lease.prepare()
    lease.close()
    assert commits == [1, 2, 3]
    assert log.read(engine.plan)[-1].phase is JournalPhase.COMPLETE
    assert not api.filters and not api.sublayers and engine._closed


def test_retained_owner_recovers_keyed_cleanup_inventory_without_id_receipts(native_model):
    lease, engine, api, journal, events = native_model
    lease.prepare()
    original = set(engine._records.values())
    engine._records.clear()
    lease._records = ()
    assert set(engine.read_owned_filters()) == original
    lease.close()
    assert not api.filters and not api.sublayers and engine._closed
    assert events.index("stop_worker") < events.index("delete_filter")
    assert set(journal.bindings[-1]) == original


@pytest.mark.parametrize(
    "damage", ["nonce", "context", "sid", "sublayer", "duplicate_id", "known_id_changed"]
)
def test_keyed_inventory_rejects_unowned_or_changed_objects_without_partial_adoption(
    native_model, damage
):
    lease, engine, api, _, events = native_model
    lease.prepare()
    native = api.filters[engine.plan.filters[0]]
    if damage != "known_id_changed":
        engine._records.clear()
    if damage == "nonce":
        changed = bytearray(c.string_at(native.data.data, native.data.size))
        changed[-1] ^= 1
        changed_tag = (c.c_ubyte * len(changed)).from_buffer_copy(changed)
        native.data = policy.Blob(len(changed), changed_tag)
    elif damage == "context":
        native.context.raw += 1
    elif damage == "sid":
        native.conditions[0].value.type = 0
    elif damage == "sublayer":
        native.sublayer = Guid.from_uuid(UUID(int=999))
    elif damage == "duplicate_id":
        api.filters[engine.plan.filters[1]].identifier = native.identifier
    else:
        native.identifier += 1000
    before = dict(engine._records)
    with pytest.raises((policy.CameraPolicyError, ValueError)):
        engine.read_owned_filters()
    assert engine._records == before and "delete_filter" not in events
    assert len(api.filters) == 4 and engine._handle.value


def test_cleanup_inventory_is_unavailable_during_pending_transaction(native_model):
    lease, engine, _, _, _ = native_model
    lease.prepare()
    engine.begin()
    with pytest.raises(policy.CameraPolicyError, match="inventory_requires_no_transaction"):
        engine.read_owned_filters()
    engine.abort()
    lease.close()
