"""In-memory lifecycle models only; no WFP, Job, profiles, capture, or network calls."""

import ctypes
import json
from dataclasses import FrozenInstanceError

import pytest

from gaze_mouse.camera_network_policy_design import (
    AuthorizationLayer,
    FilterRecord,
    PackageBlockFilter,
    PolicyLifetime,
    PreparationState,
    TemporaryPolicyPreparation,
)
from gaze_mouse.windows_isolation import AppContainerPolicy, DeviceAccess

PROFILE = AppContainerPolicy("S-1-15-2-11-22-33-44-55-66-77", DeviceAccess.WEBCAM)
OTHER_PROFILE = AppContainerPolicy("S-1-15-2-111-222-333-444-555-666-777")


class EngineModel:
    def __init__(self, calls, faults):
        self.calls, self.faults = calls, faults
        self.session = self.transaction = False
        self.lifetime = None
        self.pending, self.owned = {}, {}
        self.pending_deletes = []
        self.existing = {999: PackageBlockFilter(AuthorizationLayer.CONNECT_V4, OTHER_PROFILE.sid)}
        self.add_count = 0
        self.readback = None

    def record(self, operation):
        self.calls.append(operation)
        if operation in self.faults:
            raise self.faults.pop(operation)

    def open_dynamic(self):
        self.session = True
        self.lifetime = PolicyLifetime.DYNAMIC
        self.record("open_dynamic")

    def open_nonpersistent(self):
        self.session = True
        self.lifetime = PolicyLifetime.NONPERSISTENT
        self.record("open_nonpersistent")

    def begin(self):
        assert self.session and not self.transaction
        self.transaction = True
        self.record("begin")

    def add(self, specification):
        assert self.session and self.transaction
        self.add_count += 1
        self.record(f"add_{self.add_count}")
        self.pending[self.add_count] = specification
        return self.add_count

    def commit(self):
        assert self.transaction
        self.owned.update(self.pending)
        self.pending.clear()
        for identifier in self.pending_deletes:
            self.owned.pop(identifier)
        self.pending_deletes.clear()
        self.transaction = False
        # Also model an uncertain reply after a successful commit.
        self.record("commit")

    def read_filters(self, identifiers):
        self.record("read_filters")
        assert self.session
        if self.readback is not None:
            return self.readback
        visible = self.owned | self.pending
        for identifier in self.pending_deletes:
            visible.pop(identifier, None)
        return tuple(
            FilterRecord(identifier, visible[identifier])
            for identifier in identifiers
            if identifier in visible
        )

    def read_owned_filters(self):
        return self.read_filters(tuple(self.owned))

    def delete_filter(self, record):
        assert self.transaction and self.owned[record.identifier] == record.specification
        self.record(f"delete_{record.identifier}")
        self.pending_deletes.append(record.identifier)

    def abort(self):
        self.record("abort")
        self.pending.clear()
        self.pending_deletes.clear()
        self.transaction = False

    def close(self):
        self.record("close_engine")
        self.owner_lost()

    def owner_lost(self):
        self.session = self.transaction = False
        self.pending.clear()
        self.pending_deletes.clear()
        if self.lifetime is PolicyLifetime.DYNAMIC:
            self.owned.clear()


class WorkerModel:
    def __init__(self, calls, faults):
        self.calls, self.faults = calls, faults
        self.profile = PROFILE
        self.alive = self.suspended = True
        self.verify_count = 0

    def verify_suspended(self, profile):
        self.verify_count += 1
        operation = f"verify_{self.verify_count}"
        self.calls.append(operation)
        if operation in self.faults:
            raise self.faults.pop(operation)
        if not self.alive or not self.suspended or self.profile != profile:
            raise RuntimeError("worker_identity_or_suspension_changed")

    def stop_and_wait(self):
        self.calls.append("stop_and_wait")
        if "stop_and_wait" in self.faults:
            raise self.faults.pop("stop_and_wait")
        self.alive = False

    def resume_after_policy(self, profile):
        assert self.alive and self.suspended and self.profile == profile
        self.calls.append("resume")
        self.suspended = False
        if "resume" in self.faults:
            raise self.faults.pop("resume")

    def verify_running(self, profile):
        self.calls.append("verify_running")
        if "verify_running" in self.faults:
            raise self.faults.pop("verify_running")
        if not self.alive or self.suspended or self.profile != profile:
            raise RuntimeError("running_worker_identity_changed")


@pytest.fixture
def model(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Design test attempted a native Windows call")

    monkeypatch.setattr(ctypes, "WinDLL", forbidden, raising=False)
    calls, faults = [], {}
    engine, worker = EngineModel(calls, faults), WorkerModel(calls, faults)
    preparation = TemporaryPolicyPreparation(
        PROFILE, engine, worker, lifetime=PolicyLifetime.DYNAMIC
    )
    return preparation, engine, worker, calls, faults


def test_complete_transaction_reads_back_exact_scope_without_resuming_worker(model):
    preparation, engine, worker, calls, _ = model
    preparation.prepare()
    assert calls == [
        "verify_1",
        "open_dynamic",
        "begin",
        "add_1",
        "add_2",
        "add_3",
        "add_4",
        "verify_2",
        "read_filters",
        "verify_3",
        "commit",
        "read_filters",
        "verify_4",
    ]
    assert engine.owned == {
        1: PackageBlockFilter(AuthorizationLayer.CONNECT_V4, PROFILE.sid),
        2: PackageBlockFilter(AuthorizationLayer.CONNECT_V6, PROFILE.sid),
        3: PackageBlockFilter(AuthorizationLayer.RECEIVE_V4, PROFILE.sid),
        4: PackageBlockFilter(AuthorizationLayer.RECEIVE_V6, PROFILE.sid),
    }
    assert worker.alive and worker.suspended
    assert preparation.report() == {
        "check_kind": "camera-network-policy-design",
        "state": "prepared_inert",
        "policy_lifetime": "dynamic_owner_session",
        "planned_filter_count": 4,
        "filter_readback_verified": True,
        "session_retained": True,
        "worker_stopped": False,
        "camera_capture_authorized": False,
        "network_privacy_verified": False,
    }
    assert PROFILE.sid not in repr(tuple(engine.owned.values())) + json.dumps(preparation.report())
    preparation.close()
    assert calls[-2:] == ["stop_and_wait", "close_engine"]
    assert preparation.state is PreparationState.CLOSED
    assert not worker.alive and not engine.session and not engine.owned and not engine.pending
    assert engine.existing == {
        999: PackageBlockFilter(AuthorizationLayer.CONNECT_V4, OTHER_PROFILE.sid)
    }


@pytest.mark.parametrize(
    "operation",
    [
        "verify_1",
        "open_dynamic",
        "begin",
        "add_1",
        "add_2",
        "add_3",
        "add_4",
        "verify_2",
        "commit",
        "read_filters",
        "verify_3",
        "verify_4",
    ],
)
def test_each_preparation_failure_stops_worker_before_aborting_or_closing(model, operation):
    preparation, engine, worker, calls, faults = model
    faults[operation] = OSError("synthetic_failure")
    with pytest.raises(OSError, match="synthetic_failure"):
        preparation.prepare()
    stop = calls.index("stop_and_wait")
    assert all(
        stop < index for index, call in enumerate(calls) if call in ("abort", "close_engine")
    )
    assert preparation.state is PreparationState.CLOSED
    assert not worker.alive and not engine.session and not engine.owned and not engine.pending
    assert not preparation.report()["filter_readback_verified"]
    with pytest.raises(RuntimeError, match="not_reusable"):
        preparation.prepare()


@pytest.mark.parametrize("identifier", [True, 0, -1, 2**64, "1", None])
def test_bad_filter_identifiers_never_commit_or_authorize_capture(model, identifier):
    preparation, engine, _, calls, _ = model
    original = engine.add

    def add(specification):
        original(specification)
        return identifier

    engine.add = add
    with pytest.raises(ValueError, match="invalid_camera_policy_filter_id"):
        preparation.prepare()
    assert "commit" not in calls
    assert calls[-3:] == ["stop_and_wait", "abort", "close_engine"]
    assert not engine.pending and not engine.owned


def test_duplicate_filter_ids_abort_entire_transaction(model):
    preparation, engine, _, calls, _ = model
    original = engine.add
    engine.add = lambda specification: (original(specification), 1)[1]
    with pytest.raises(RuntimeError, match="duplicate_camera_policy_filter_id"):
        preparation.prepare()
    assert "commit" not in calls and not engine.owned and not engine.pending


@pytest.mark.parametrize(
    "mismatch", ["sid", "layer", "id", "missing", "duplicate", "extra", "type"]
)
@pytest.mark.parametrize("phase", ["pending", "committed"])
def test_readback_rejects_wrong_scope_and_partial_or_duplicate_receipts(model, mismatch, phase):
    preparation, engine, _, calls, _ = model
    records = [
        FilterRecord(index, PackageBlockFilter(layer, PROFILE.sid))
        for index, layer in enumerate(AuthorizationLayer, 1)
    ]
    if mismatch == "sid":
        records[0] = FilterRecord(
            1, PackageBlockFilter(AuthorizationLayer.CONNECT_V4, OTHER_PROFILE.sid)
        )
    elif mismatch == "layer":
        records[0] = FilterRecord(1, PackageBlockFilter(AuthorizationLayer.RECEIVE_V4, PROFILE.sid))
    elif mismatch == "id":
        records[0] = FilterRecord(123, records[0].specification)
    elif mismatch == "missing":
        records.pop()
    elif mismatch == "duplicate":
        records[-1] = records[0]
    elif mismatch == "extra":
        records.append(FilterRecord(123, records[0].specification))
    else:
        records[0] = "untrusted_record"
    original = engine.read_filters

    def read(identifiers):
        result = original(identifiers)
        return tuple(records) if engine.transaction == (phase == "pending") else result

    engine.read_filters = read
    with pytest.raises(RuntimeError, match="camera_policy_readback_mismatch"):
        preparation.prepare()
    if phase == "pending":
        assert calls[-3:] == ["stop_and_wait", "abort", "close_engine"]
        assert "commit" not in calls
    else:
        assert calls[-2:] == ["stop_and_wait", "close_engine"]
        assert "commit" in calls and "abort" not in calls
    assert not engine.owned and not engine.pending


def test_readback_order_is_not_identity_and_does_not_require_backend_sorting(model):
    preparation, engine, _, _, _ = model
    engine.readback = tuple(
        reversed(
            [
                FilterRecord(index, PackageBlockFilter(layer, PROFILE.sid))
                for index, layer in enumerate(AuthorizationLayer, 1)
            ]
        )
    )
    preparation.prepare()
    assert preparation.state is PreparationState.PREPARED
    preparation.close()


@pytest.mark.parametrize("phase", ["pending", "committed"])
@pytest.mark.parametrize("lifetime", list(PolicyLifetime))
def test_read_failure_on_either_side_of_commit_stops_worker_and_cleans_owned_state(
    model, phase, lifetime
):
    _, engine, worker, calls, _ = model
    preparation = TemporaryPolicyPreparation(PROFILE, engine, worker, lifetime=lifetime)
    original = engine.read_filters
    failed = False

    def read(identifiers):
        nonlocal failed
        result = original(identifiers)
        if not failed and engine.transaction == (phase == "pending"):
            failed = True
            raise OSError("readback_unavailable")
        return result

    engine.read_filters = read
    with pytest.raises(OSError, match="readback_unavailable"):
        preparation.prepare()
    assert failed and preparation.state is PreparationState.CLOSED
    stop = calls.index("stop_and_wait")
    assert calls[:stop].count("commit") == (phase == "committed")
    assert all(
        stop < index for index, call in enumerate(calls) if call in ("abort", "close_engine")
    )
    assert not worker.alive and not engine.session and not engine.pending and not engine.owned
    assert not preparation.report()["filter_readback_verified"]


@pytest.mark.parametrize("change_after", ["add", "precommit_readback", "committed_readback"])
@pytest.mark.parametrize("attribute", ["profile", "alive", "suspended"])
def test_worker_identity_and_suspension_are_rechecked_around_commit(model, change_after, attribute):
    preparation, engine, worker, calls, _ = model
    value = OTHER_PROFILE if attribute == "profile" else False
    if change_after == "add":
        original = engine.add

        def add(specification):
            result = original(specification)
            setattr(worker, attribute, value)
            return result

        engine.add = add
    else:
        original = engine.read_filters

        def read(identifiers):
            transaction_pending = engine.transaction
            result = original(identifiers)
            if transaction_pending == (change_after == "precommit_readback"):
                setattr(worker, attribute, value)
            return result

        engine.read_filters = read
    with pytest.raises(RuntimeError, match="worker_identity_or_suspension_changed"):
        preparation.prepare()
    assert ("commit" in calls) == (change_after == "committed_readback")
    assert not engine.session and not worker.alive


def test_uncertain_worker_stop_retains_filters_and_owner_for_explicit_retry(model):
    preparation, engine, worker, calls, faults = model
    preparation.prepare()
    faults["stop_and_wait"] = OSError("worker_stop_unconfirmed")
    with pytest.raises(OSError, match="worker_stop_unconfirmed"):
        preparation.close()
    assert calls[-1] == "stop_and_wait" and "close_engine" not in calls
    assert engine.session and len(engine.owned) == 4 and worker.alive
    assert preparation.state is PreparationState.FAILED
    assert not preparation.report()["filter_readback_verified"]
    preparation.close()
    assert calls[-2:] == ["stop_and_wait", "close_engine"]
    assert not engine.session and not worker.alive


def test_session_close_failure_retains_owner_but_does_not_restart_stopped_worker(model):
    preparation, engine, worker, calls, faults = model
    preparation.prepare()
    faults["close_engine"] = OSError("session_close_unconfirmed")
    with pytest.raises(ExceptionGroup, match="camera_policy_cleanup_failed") as error:
        preparation.close()
    assert str(error.value.exceptions[0]) == "session_close_unconfirmed"
    assert engine.session and len(engine.owned) == 4 and not worker.alive
    assert preparation.report()["session_retained"]
    preparation.close()
    assert calls.count("stop_and_wait") == 1 and calls.count("close_engine") == 2
    assert preparation.state is PreparationState.CLOSED and not engine.session


def test_primary_abort_and_close_failures_all_survive_and_retry_is_explicit(model):
    preparation, engine, worker, _, faults = model
    faults.update(
        {operation: OSError(operation) for operation in ("add_3", "abort", "close_engine")}
    )
    with pytest.raises(ExceptionGroup, match="preparation_and_cleanup_failed") as error:
        preparation.prepare()
    assert str(error.value.exceptions[0]) == "add_3"
    cleanup = error.value.exceptions[1]
    assert isinstance(cleanup, ExceptionGroup)
    assert [str(failure) for failure in cleanup.exceptions] == ["abort", "close_engine"]
    assert not worker.alive and engine.session and engine.transaction
    preparation.close()
    assert (
        preparation.state is PreparationState.CLOSED and not engine.pending and not engine.session
    )


def test_failed_abort_still_attempts_dynamic_session_close_without_hiding_error(model):
    preparation, engine, _, calls, faults = model
    faults.update({operation: OSError(operation) for operation in ("add_2", "abort")})
    with pytest.raises(ExceptionGroup, match="preparation_and_cleanup_failed"):
        preparation.prepare()
    assert calls[-3:] == ["stop_and_wait", "abort", "close_engine"]
    assert not engine.session and not preparation.report()["session_retained"]
    preparation.close()
    assert preparation.state is PreparationState.CLOSED


def test_interruption_after_partial_acquisition_also_cleans_in_safe_order(model):
    preparation, engine, worker, calls, faults = model
    faults["add_2"] = KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt):
        preparation.prepare()
    assert calls[-3:] == ["stop_and_wait", "abort", "close_engine"]
    assert not worker.alive and not engine.session


def test_prepare_failure_with_uncertain_stop_does_not_discard_active_transaction(model):
    preparation, engine, worker, calls, faults = model
    faults.update({operation: OSError(operation) for operation in ("add_3", "stop_and_wait")})
    with pytest.raises(ExceptionGroup, match="preparation_and_cleanup_failed") as error:
        preparation.prepare()
    assert [str(failure) for failure in error.value.exceptions] == ["add_3", "stop_and_wait"]
    assert calls[-1] == "stop_and_wait" and engine.session and engine.transaction and worker.alive
    preparation.close()
    assert calls[-3:] == ["stop_and_wait", "abort", "close_engine"]


def test_owner_loss_demonstrates_why_dynamic_cleanup_is_not_capture_authorization(model):
    preparation, engine, worker, _, _ = model
    preparation.prepare()
    engine.owner_lost()
    assert not engine.owned and worker.alive and worker.suspended
    # PREPARED was only an inert preparation receipt, not a live health check.
    assert preparation.state is PreparationState.PREPARED
    assert not preparation.report()["camera_capture_authorized"]
    assert not preparation.report()["network_privacy_verified"]
    preparation.close()
    assert not worker.alive


def test_close_before_prepare_and_repeated_close_never_open_session(model):
    preparation, engine, worker, calls, _ = model
    preparation.close()
    preparation.close()
    assert calls == ["stop_and_wait"] and not engine.session and not worker.alive
    with pytest.raises(RuntimeError, match="not_reusable"):
        preparation.prepare()


@pytest.mark.parametrize(
    "sid",
    [
        "S-1-15-2-1",
        "S-1-15-2-2",
        "S-1-15-3-1",
        "S-1-5-18",
        "S-1-15-2-11-22-33-44-55-66",
        "S-1-15-2-11-22-33-44-55-66-77-88",
        "S-1-15-2-01-22-33-44-55-66-77",
        "S-1-15-2-4294967296-22-33-44-55-66-77",
        None,
    ],
)
def test_broad_or_noncanonical_scope_is_rejected_without_windows_calls(sid):
    with pytest.raises(ValueError):
        PackageBlockFilter(AuthorizationLayer.CONNECT_V4, sid)


def test_filter_is_immutable_and_cannot_choose_arbitrary_layer_or_nonprofile_identity():
    specification = PackageBlockFilter(AuthorizationLayer.CONNECT_V4, PROFILE.sid)
    with pytest.raises(FrozenInstanceError):
        specification.package_sid = OTHER_PROFILE.sid
    with pytest.raises(ValueError, match="invalid_camera_policy_layer"):
        PackageBlockFilter("FWPM_LAYER_OUTBOUND_TRANSPORT_V4", PROFILE.sid)
    with pytest.raises(ValueError, match="invalid_camera_policy_profile"):
        TemporaryPolicyPreparation(PROFILE.sid, None, None, lifetime=PolicyLifetime.DYNAMIC)


@pytest.fixture
def nonpersistent_model(model):
    _, engine, worker, calls, faults = model
    preparation = TemporaryPolicyPreparation(
        PROFILE, engine, worker, lifetime=PolicyLifetime.NONPERSISTENT
    )
    return preparation, engine, worker, calls, faults


def test_activation_reads_back_before_and_after_resume_and_health_checks_running_owner(
    nonpersistent_model,
):
    preparation, engine, worker, calls, _ = nonpersistent_model
    preparation.prepare()
    calls.clear()
    preparation.activate()
    assert calls == [
        "verify_5",
        "read_filters",
        "verify_6",
        "resume",
        "verify_running",
        "read_filters",
        "verify_running",
    ]
    assert preparation.state is PreparationState.ACTIVE and not worker.suspended
    assert preparation.report()["filter_readback_verified"]
    assert not preparation.report()["camera_capture_authorized"]
    assert not preparation.report()["network_privacy_verified"]
    preparation.check_health()
    assert calls[-3:] == ["verify_running", "read_filters", "verify_running"]
    with pytest.raises(RuntimeError, match="activation_requires_prepared"):
        preparation.activate()
    preparation.close()
    assert not worker.alive and not engine.owned
    assert calls.index("stop_and_wait") < calls.index("delete_1") < calls.index("close_engine")


def test_dynamic_preparation_cannot_activate_even_after_successful_readback(model):
    preparation, _, worker, calls, _ = model
    preparation.prepare()
    with pytest.raises(RuntimeError, match="requires_nonpersistent"):
        preparation.activate()
    assert worker.suspended and "resume" not in calls
    preparation.close()


@pytest.mark.parametrize("fault", ["read_filters", "resume", "verify_running"])
def test_activation_failure_stops_worker_before_policy_cleanup(nonpersistent_model, fault):
    preparation, engine, worker, calls, faults = nonpersistent_model
    preparation.prepare()
    calls.clear()
    faults[fault] = OSError("activation_fault")
    with pytest.raises(OSError, match="activation_fault"):
        preparation.activate()
    assert ("resume" in calls) == (fault != "read_filters")
    assert not worker.alive and not engine.owned and not engine.session
    assert preparation.state is PreparationState.CLOSED
    assert calls.index("stop_and_wait") < calls.index("delete_1") < calls.index("close_engine")


def test_post_resume_policy_loss_is_rejected_before_active_state(nonpersistent_model):
    preparation, engine, worker, calls, _ = nonpersistent_model
    preparation.prepare()
    resume = worker.resume_after_policy

    def lose_policy(profile):
        resume(profile)
        engine.owned.pop(1)

    worker.resume_after_policy = lose_policy
    with pytest.raises(RuntimeError, match="readback_mismatch"):
        preparation.activate()
    assert preparation.state is PreparationState.CLOSED and not worker.alive and not engine.owned
    assert not preparation.report()["filter_readback_verified"]
    assert calls.index("stop_and_wait") < calls.index("delete_2")


def test_running_health_failure_with_uncertain_stop_retains_policy_for_explicit_retry(
    nonpersistent_model,
):
    preparation, engine, worker, calls, faults = nonpersistent_model
    preparation.prepare()
    preparation.activate()
    calls.clear()
    faults.update(verify_running=OSError("token_changed"), stop_and_wait=OSError("stop_unknown"))
    with pytest.raises(ExceptionGroup, match="health_and_cleanup_failed"):
        preparation.check_health()
    assert calls == ["verify_running", "stop_and_wait"]
    assert preparation.state is PreparationState.FAILED and worker.alive and len(engine.owned) == 4
    preparation.close()
    assert preparation.state is PreparationState.CLOSED and not worker.alive and not engine.owned


def test_nonpersistent_filters_survive_owner_loss_instead_of_failing_open(nonpersistent_model):
    preparation, engine, worker, _, _ = nonpersistent_model
    preparation.prepare()
    expected = dict(engine.owned)
    engine.owner_lost()
    assert engine.owned == expected and len(expected) == 4 and not engine.session
    assert worker.alive and worker.suspended
    assert not preparation.report()["camera_capture_authorized"]
    # An abandoned static policy needs a separately authenticated recovery
    # session/journal. This model deliberately does not invent that proof.


def test_nonpersistent_cleanup_waits_then_deletes_only_owned_filters_and_rechecks(
    nonpersistent_model,
):
    preparation, engine, worker, calls, _ = nonpersistent_model
    preparation.prepare()
    preparation.close()
    assert calls[-10:] == [
        "stop_and_wait",
        "read_filters",
        "begin",
        "delete_1",
        "delete_2",
        "delete_3",
        "delete_4",
        "commit",
        "read_filters",
        "close_engine",
    ]
    assert preparation.state is PreparationState.CLOSED
    assert not engine.owned and not engine.pending_deletes and not worker.alive
    assert engine.existing == {
        999: PackageBlockFilter(AuthorizationLayer.CONNECT_V4, OTHER_PROFILE.sid)
    }


@pytest.mark.parametrize(
    "operation", ["verify_1", "open_nonpersistent", "begin", "add_3", "verify_2", "commit"]
)
def test_nonpersistent_prepare_failure_or_uncertain_commit_has_no_orphaned_filters(
    nonpersistent_model, operation
):
    preparation, engine, worker, _, faults = nonpersistent_model
    faults[operation] = OSError(operation)
    with pytest.raises(OSError, match=operation):
        preparation.prepare()
    assert preparation.state is PreparationState.CLOSED
    assert not engine.session and not engine.pending and not engine.owned and not worker.alive


@pytest.mark.parametrize("operation", ["begin", "delete_1", "delete_3", "commit", "read_filters"])
def test_nonpersistent_deletion_failure_retains_cleanup_owner_until_explicit_retry(
    nonpersistent_model, operation
):
    preparation, engine, worker, calls, faults = nonpersistent_model
    preparation.prepare()
    faults[operation] = OSError(operation)
    with pytest.raises(ExceptionGroup, match="camera_policy_cleanup_failed"):
        preparation.close()
    assert "close_engine" not in calls and engine.session and not worker.alive
    assert preparation.state is PreparationState.FAILED
    assert preparation.report()["session_retained"]
    preparation.close()
    assert preparation.state is PreparationState.CLOSED
    assert not engine.session and not engine.owned and not engine.pending_deletes
    assert calls.count("stop_and_wait") == 1


def test_nonpersistent_abort_failure_keeps_session_and_uncommitted_state_for_retry(
    nonpersistent_model,
):
    preparation, engine, worker, calls, faults = nonpersistent_model
    faults.update({operation: OSError(operation) for operation in ("add_3", "abort")})
    with pytest.raises(ExceptionGroup, match="preparation_and_cleanup_failed"):
        preparation.prepare()
    assert calls[-2:] == ["stop_and_wait", "abort"]
    assert (
        "close_engine" not in calls and engine.session and engine.transaction and not worker.alive
    )
    preparation.close()
    assert (
        preparation.state is PreparationState.CLOSED and not engine.pending and not engine.session
    )


@pytest.mark.parametrize("mismatch", ["sid", "id", "duplicate", "type"])
def test_nonpersistent_cleanup_refuses_foreign_or_replaced_filter_receipts(
    nonpersistent_model, mismatch
):
    preparation, engine, _, calls, _ = nonpersistent_model
    preparation.prepare()
    records = list(engine.read_filters((1, 2, 3, 4)))
    if mismatch == "sid":
        records[0] = FilterRecord(
            1, PackageBlockFilter(AuthorizationLayer.CONNECT_V4, OTHER_PROFILE.sid)
        )
    elif mismatch == "id":
        records[0] = FilterRecord(999, records[0].specification)
    elif mismatch == "duplicate":
        records[1] = records[0]
    else:
        records[0] = "invalid_record"
    engine.readback = tuple(records)
    with pytest.raises(ExceptionGroup, match="camera_policy_cleanup_failed") as error:
        preparation.close()
    assert str(error.value.exceptions[0]) == "camera_policy_cleanup_scope_mismatch"
    assert not any(call.startswith("delete_") for call in calls)
    assert "close_engine" not in calls and engine.session and len(engine.owned) == 4
    engine.readback = None
    preparation.close()
    assert not engine.session and not engine.owned


def test_nonpersistent_cleanup_accepts_already_missing_owned_filters_without_deleting_others(
    nonpersistent_model,
):
    preparation, engine, _, calls, _ = nonpersistent_model
    preparation.prepare()
    engine.owned.pop(2)
    preparation.close()
    assert "delete_2" not in calls and not engine.owned and engine.existing.keys() == {999}


def test_nonpersistent_removal_requires_final_absence_readback_not_just_successful_delete(
    nonpersistent_model,
):
    preparation, engine, _, calls, _ = nonpersistent_model
    preparation.prepare()
    original = engine.read_filters
    stale = original((1, 2, 3, 4))

    def read(identifiers):
        result = original(identifiers)
        return result if result else stale

    engine.read_filters = read
    with pytest.raises(ExceptionGroup, match="camera_policy_cleanup_failed") as error:
        preparation.close()
    assert str(error.value.exceptions[0]) == "camera_policy_filter_removal_unconfirmed"
    assert not engine.owned and engine.session and "close_engine" not in calls
    engine.read_filters = original
    preparation.close()
    assert not engine.session and preparation.state is PreparationState.CLOSED


def test_lifetime_selection_requires_enum_not_an_unclear_boolean_or_raw_string(model):
    _, engine, worker, _, _ = model
    for lifetime in (True, None, "nonpersistent_explicit_cleanup"):
        with pytest.raises(ValueError, match="invalid_camera_policy_lifetime"):
            TemporaryPolicyPreparation(PROFILE, engine, worker, lifetime=lifetime)


def test_health_rechecks_worker_and_all_filters_without_resuming(nonpersistent_model):
    preparation, engine, worker, calls, _ = nonpersistent_model
    preparation.prepare()
    before = len(calls)
    preparation.check_health()
    assert calls[before:] == ["verify_5", "read_filters", "verify_6"]
    assert worker.alive and worker.suspended and len(engine.owned) == 4
    assert preparation.report()["filter_readback_verified"]
    assert not preparation.report()["camera_capture_authorized"]
    preparation.close()


@pytest.mark.parametrize("fault", ["missing_filter", "worker_changed", "read_failed", "bfe_lost"])
def test_health_loss_stops_worker_before_cleanup_without_reconnecting(nonpersistent_model, fault):
    preparation, engine, worker, calls, faults = nonpersistent_model
    preparation.prepare()
    before = len(calls)
    if fault == "missing_filter":
        engine.owned.pop(2)
    elif fault == "worker_changed":
        worker.suspended = False
    elif fault == "read_failed":
        faults["read_filters"] = OSError("engine_query_failed")
    else:
        engine.owned.clear()
    with pytest.raises((OSError, RuntimeError)):
        preparation.check_health()
    assert not worker.alive and preparation.state is PreparationState.CLOSED
    assert not engine.owned and not engine.session
    assert "open_nonpersistent" not in calls[before:] and "add_1" not in calls[before:]
    if any(call.startswith("delete_") for call in calls[before:]):
        assert calls.index("stop_and_wait") < next(
            index for index, call in enumerate(calls) if call.startswith("delete_")
        )
    assert not preparation.report()["filter_readback_verified"]


def test_health_and_stop_failure_preserve_both_errors_and_policy_owner(nonpersistent_model):
    preparation, engine, worker, calls, faults = nonpersistent_model
    preparation.prepare()
    primary, cleanup = OSError("query_failed"), OSError("stop_failed")
    faults.update(read_filters=primary, stop_and_wait=cleanup)
    with pytest.raises(ExceptionGroup, match="health_and_cleanup_failed") as error:
        preparation.check_health()
    assert error.value.exceptions == (primary, cleanup)
    assert worker.alive and engine.session and len(engine.owned) == 4
    assert "close_engine" not in calls and not any(call.startswith("delete_") for call in calls)
    assert preparation.state is PreparationState.FAILED
    preparation.close()
    assert preparation.state is PreparationState.CLOSED


@pytest.mark.parametrize("phase", ["new", "closed", "failed"])
def test_health_requires_prepared_state_and_never_reopens(nonpersistent_model, phase):
    preparation, _, _, calls, _ = nonpersistent_model
    if phase == "closed":
        preparation.close()
    elif phase == "failed":
        preparation._state = PreparationState.FAILED
    before = list(calls)
    with pytest.raises(RuntimeError, match="health_requires_prepared_state"):
        preparation.check_health()
    assert calls == before


def test_in_memory_owned_inventory_cleans_filters_when_id_receipts_were_not_retained(
    nonpersistent_model,
):
    preparation, engine, worker, calls, _ = nonpersistent_model
    preparation.prepare()
    preparation._records = ()
    preparation.close()
    assert not worker.alive and not engine.owned and not engine.session
    assert calls.index("stop_and_wait") < calls.index("delete_1")
    assert set(engine.existing) == {999}
