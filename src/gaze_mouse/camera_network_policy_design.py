"""WFP lifecycle: application activation remains blocked pending native validation.

Preparation never resumes a worker or authorizes capture. Dynamic session cleanup
after owner death can precede worker termination; normal teardown is not proof of
fail-closed abnormal teardown. See docs/CAMERA-NETWORK-POLICY-DESIGN.md.
"""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import ClassVar, Protocol

from .windows_isolation import AppContainerPolicy


class AuthorizationLayer(StrEnum):
    CONNECT_V4 = "FWPM_LAYER_ALE_AUTH_CONNECT_V4"
    CONNECT_V6 = "FWPM_LAYER_ALE_AUTH_CONNECT_V6"
    RECEIVE_V4 = "FWPM_LAYER_ALE_AUTH_RECV_ACCEPT_V4"
    RECEIVE_V6 = "FWPM_LAYER_ALE_AUTH_RECV_ACCEPT_V6"


@dataclass(frozen=True)
class PackageBlockFilter:
    """One exact root AppContainer SID; no address, port, or protocol exemptions."""

    layer: AuthorizationLayer
    package_sid: str = field(repr=False)
    condition: ClassVar[str] = "FWPM_CONDITION_ALE_PACKAGE_ID"
    value_type: ClassVar[str] = "FWP_SID"
    match: ClassVar[str] = "FWP_MATCH_EQUAL"
    action: ClassVar[str] = "FWP_ACTION_BLOCK"

    def __post_init__(self):
        if not isinstance(self.layer, AuthorizationLayer):
            raise ValueError("invalid_camera_policy_layer")
        AppContainerPolicy(self.package_sid)
        parts = self.package_sid.split("-")[4:]
        # Root profile hashes have seven DWORDs. Never accept ALL APPLICATION
        # PACKAGES, capability/user SIDs, or child profiles through this API.
        if len(parts) != 7 or any(str(int(part)) != part for part in parts):
            raise ValueError("camera_policy_requires_exact_root_profile")


@dataclass(frozen=True)
class FilterRecord:
    identifier: int = field(repr=False)
    specification: PackageBlockFilter

    def __post_init__(self):
        if type(self.identifier) is not int or not 0 < self.identifier < 2**64:
            raise ValueError("invalid_camera_policy_filter_id")
        if not isinstance(self.specification, PackageBlockFilter):
            raise ValueError("invalid_camera_policy_filter_record")


class PolicyLifetime(StrEnum):
    DYNAMIC = "dynamic_owner_session"
    NONPERSISTENT = "nonpersistent_explicit_cleanup"


class PolicyEngine(Protocol):
    """Single-session contract; production activation remains blocked.

    Use fresh sessions/owned sublayers, no persistent objects or global options.
    Nonpersistent filters survive session close; dynamic filters do not. close
    must be safe after a partial open. abort is idempotent without a transaction.
    delete_filter must recheck the complete expected owned filter, never blindly
    delete an ID that could now identify a different object. Failures retain
    resources for explicit cleanup retry. read_filters must also observe this
    session's pending transaction, so preparation can reject it before commit.
    """

    def open_dynamic(self) -> None: ...
    def open_nonpersistent(self) -> None: ...
    def begin(self) -> None: ...
    def add(self, specification: PackageBlockFilter) -> int: ...
    def commit(self) -> None: ...
    def read_filters(self, identifiers: tuple[int, ...]) -> tuple[FilterRecord, ...]: ...
    def read_owned_filters(self) -> tuple[FilterRecord, ...]: ...
    def delete_filter(self, record: FilterRecord) -> None: ...
    def abort(self) -> None: ...
    def close(self) -> None: ...


class SuspendedCameraWorker(Protocol):
    """Owned-worker contract, not a PID supplied by a message.

    verify_suspended must pin the actual primary token/profile and suspended
    state, verify no network grants/loopback exemption and atomic owned-job
    membership. stop_and_wait must confirm the whole owned job is quiescent,
    not just signal termination or observe the primary process exiting.
    """

    def verify_suspended(self, profile: AppContainerPolicy) -> None: ...
    def resume_after_policy(self, profile: AppContainerPolicy) -> None: ...
    def verify_running(self, profile: AppContainerPolicy) -> None: ...
    def stop_and_wait(self) -> None: ...


class PreparationState(StrEnum):
    NEW = "new"
    PREPARING = "preparing"
    PREPARED = "prepared_inert"
    ACTIVATING = "activating"
    ACTIVE = "active"
    STOPPING = "stopping"
    FAILED = "failed"
    CLOSED = "closed"


class TemporaryPolicyPreparation:
    """Single-caller lifecycle; prepare is inert, activate requires caller authorization."""

    def __init__(
        self,
        profile: AppContainerPolicy,
        engine: PolicyEngine,
        worker: SuspendedCameraWorker,
        *,
        lifetime: PolicyLifetime,
    ):
        if not isinstance(profile, AppContainerPolicy):
            raise ValueError("invalid_camera_policy_profile")
        if not isinstance(lifetime, PolicyLifetime):
            raise ValueError("invalid_camera_policy_lifetime")
        self._filters = tuple(
            PackageBlockFilter(layer, profile.sid) for layer in AuthorizationLayer
        )
        self._profile, self._engine, self._worker = profile, engine, worker
        self._lifetime = lifetime
        self._state = PreparationState.NEW
        self._session_retained = self._transaction_pending = self._worker_stopped = False
        self._readback_verified = False
        self._engine_cleanup_pending = False
        self._records: tuple[FilterRecord, ...] = ()

    @property
    def state(self) -> PreparationState:
        return self._state

    def prepare(self) -> None:
        if self._state is not PreparationState.NEW:
            raise RuntimeError("camera_policy_preparation_not_reusable")
        self._state = PreparationState.PREPARING
        try:
            self._worker.verify_suspended(self._profile)
            # Mark acquisition attempts before calls: a failing adapter may have
            # partially acquired a session/transaction that still needs cleanup.
            self._session_retained = True
            if self._lifetime is PolicyLifetime.DYNAMIC:
                self._engine.open_dynamic()
            else:
                self._engine.open_nonpersistent()
            self._transaction_pending = True
            self._engine.begin()
            records = []
            for specification in self._filters:
                record = FilterRecord(self._engine.add(specification), specification)
                if any(existing.identifier == record.identifier for existing in records):
                    raise RuntimeError("duplicate_camera_policy_filter_id")
                records.append(record)
            self._records = tuple(records)
            self._worker.verify_suspended(self._profile)
            # Reject mismatched pending filters before they become active. A
            # readback can take time, so recheck the worker again before commit.
            self._verify_filter_readback()
            self._worker.verify_suspended(self._profile)
            self._engine.commit()
            self._transaction_pending = False
            self._verify_filter_readback()
            self._worker.verify_suspended(self._profile)
            self._readback_verified = True
            self._state = PreparationState.PREPARED
        except BaseException as failure:
            self._state = PreparationState.FAILED
            try:
                self.close()
            except BaseException as cleanup_failure:
                raise BaseExceptionGroup(
                    "camera_policy_preparation_and_cleanup_failed", [failure, cleanup_failure]
                ) from None
            raise

    def _verify_filter_readback(self) -> None:
        observed = self._engine.read_filters(tuple(record.identifier for record in self._records))
        if (
            not isinstance(observed, tuple)
            or len(observed) != len(self._records)
            or any(not isinstance(record, FilterRecord) for record in observed)
            or set(observed) != set(self._records)
        ):
            raise RuntimeError("camera_policy_readback_mismatch")

    def activate(self) -> None:
        """Explicit transition only; not evidence of privacy, recovery, or trusted source.

        Production callers must enforce the independent capture/native gates.
        Dynamic filters are deliberately ineligible for an executing camera.
        """
        if self._state is not PreparationState.PREPARED:
            raise RuntimeError("camera_policy_activation_requires_prepared_state")
        if self._lifetime is not PolicyLifetime.NONPERSISTENT:
            raise RuntimeError("camera_policy_activation_requires_nonpersistent_policy")
        self.check_health()
        self._state = PreparationState.ACTIVATING
        self._readback_verified = False
        try:
            self._worker.resume_after_policy(self._profile)
            self._worker.verify_running(self._profile)
            self._verify_filter_readback()
            self._worker.verify_running(self._profile)
            self._readback_verified = True
            self._state = PreparationState.ACTIVE
        except BaseException as failure:
            self._state = PreparationState.FAILED
            try:
                self.close()
            except BaseException as cleanup_failure:
                raise BaseExceptionGroup(
                    "camera_policy_activation_and_cleanup_failed", [failure, cleanup_failure]
                ) from None
            raise

    def check_health(self) -> None:
        """Recheck held/running ownership; loss stops the worker, never reconnects.

        This is a point-in-time observation, not evidence against protection gaps
        between checks or BFE interruption. It never authorizes capture/resume.
        """
        if self._state not in (PreparationState.PREPARED, PreparationState.ACTIVE):
            raise RuntimeError("camera_policy_health_requires_prepared_state")
        verify = (
            self._worker.verify_running
            if self._state is PreparationState.ACTIVE
            else self._worker.verify_suspended
        )
        self._readback_verified = False
        try:
            verify(self._profile)
            self._verify_filter_readback()
            verify(self._profile)
        except BaseException as failure:
            self._state = PreparationState.FAILED
            try:
                self.close()
            except BaseException as cleanup_failure:
                raise BaseExceptionGroup(
                    "camera_policy_health_and_cleanup_failed", [failure, cleanup_failure]
                ) from None
            raise
        self._readback_verified = True

    def close(self) -> None:
        if self._state is PreparationState.CLOSED:
            return
        self._state = PreparationState.STOPPING
        self._readback_verified = False
        if not self._worker_stopped:
            try:
                self._worker.stop_and_wait()
            except BaseException:
                self._state = PreparationState.FAILED
                # Removing an active block while worker stop is uncertain is unsafe.
                raise
            self._worker_stopped = True
        failures = []
        if self._session_retained:
            if self._transaction_pending:
                try:
                    self._engine.abort()
                    self._transaction_pending = False
                except BaseException as failure:
                    failures.append(failure)
            if self._lifetime is PolicyLifetime.NONPERSISTENT:
                if not failures and self._engine_cleanup_pending:
                    try:
                        # The adapter may have left its sublayer-removal
                        # transaction pending after close failed.
                        self._engine.abort()
                        self._engine_cleanup_pending = False
                    except BaseException as failure:
                        failures.append(failure)
                if not failures:
                    try:
                        self._delete_nonpersistent_filters()
                    except BaseException as failure:
                        failures.append(failure)
                if failures:
                    # Closing this engine does not remove static filters. Keep
                    # the owner/journal contract alive until absence is verified.
                    self._state = PreparationState.FAILED
                    raise BaseExceptionGroup("camera_policy_cleanup_failed", failures)
            try:
                self._engine_cleanup_pending = True
                self._engine.close()
            except BaseException as failure:
                failures.append(failure)
            else:
                self._session_retained = self._transaction_pending = False
                self._engine_cleanup_pending = False
                self._records = ()
        if failures:
            self._state = PreparationState.FAILED
            raise BaseExceptionGroup("camera_policy_cleanup_failed", failures)
        self._state = PreparationState.CLOSED

    def _delete_nonpersistent_filters(self) -> None:
        # Query the adapter's fixed owned keys as well as known ID receipts: an
        # interrupted add can leave fewer receipts than planned native objects.
        observed = self._engine.read_owned_filters()
        expected = {record.specification: record for record in self._records}
        if (
            not isinstance(observed, tuple)
            or any(not isinstance(record, FilterRecord) for record in observed)
            or len(observed) > len(self._filters)
            or len({record.identifier for record in observed}) != len(observed)
            or len({record.specification for record in observed}) != len(observed)
            or any(
                record.specification not in self._filters
                or (record.specification in expected and expected[record.specification] != record)
                for record in observed
            )
        ):
            raise RuntimeError("camera_policy_cleanup_scope_mismatch")
        self._records = observed
        if observed:
            self._transaction_pending = True
            self._engine.begin()
            for record in observed:
                self._engine.delete_filter(record)
            self._engine.commit()
            self._transaction_pending = False
        if self._engine.read_owned_filters() != ():
            raise RuntimeError("camera_policy_filter_removal_unconfirmed")
        self._records = ()

    def report(self) -> dict:
        """Anonymous design status, never native privacy or capture authorization evidence."""
        return {
            "check_kind": "camera-network-policy-design",
            "state": self._state.value,
            "policy_lifetime": self._lifetime.value,
            "planned_filter_count": len(self._filters),
            "filter_readback_verified": self._readback_verified,
            "session_retained": self._session_retained,
            "worker_stopped": self._worker_stopped,
            "camera_capture_authorized": False,
            "network_privacy_verified": False,
        }
