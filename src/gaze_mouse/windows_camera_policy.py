"""Restricted WFP adapter for explicitly consented experimental capture.

The dedicated, explicitly approved profile/filter probe can bind native APIs.
Construction or satisfying the journal protocol does not authorize capture.
"""

import ctypes as c
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Protocol
from uuid import UUID, uuid4

from .camera_network_policy_design import (
    AuthorizationLayer,
    FilterRecord,
    PackageBlockFilter,
    PolicyLifetime,
)
from .windows_isolation import AppContainerPolicy
from .windows_policy_types import Blob, Condition, Filter, Guid, Session, Sublayer, bind_native_api

NATIVE_POLICY_ACTIVATION_BLOCK = ""
FILTER_NOT_FOUND = 0x80320003
SUBLAYER_NOT_FOUND = 0x80320007
NO_TRANSACTION = 0x8032000D
# The approved Windows trial read back 0xFFFE when 0xFFFF was requested.
# Request one explicit value; ownership readback must still match it exactly.
SUBLAYER_WEIGHT = 0xFFFE
FWPM_FILTER_FLAG_INDEXED = 0x00000040
PACKAGE_CONDITION = UUID("71bc78fa-f17c-4997-a602-6abb261f351c")
LAYERS = {
    AuthorizationLayer.CONNECT_V4: UUID("c38d57d1-05a7-4c33-904f-7fbceee60e82"),
    AuthorizationLayer.CONNECT_V6: UUID("4a72393b-319f-44bc-84c3-ba54dcb3b6b4"),
    AuthorizationLayer.RECEIVE_V4: UUID("e1cd9fe7-f4b5-4273-96c0-592e487b8650"),
    AuthorizationLayer.RECEIVE_V6: UUID("a3b42c97-9f04-4672-b87e-cee9c483257f"),
}


@dataclass(frozen=True)
class SublayerReadback:
    """Anonymous comparison only; no key, nonce, SID, or native pointer escapes."""

    key_matches: bool
    flags: int
    provider_present: bool
    weight: int
    tag_size: int
    tag_matches: bool

    @property
    def mismatched_fields(self) -> tuple[str, ...]:
        return tuple(
            name
            for name, matches in (
                ("key", self.key_matches),
                ("flags", self.flags == 0),
                ("provider", not self.provider_present),
                ("weight", self.weight == SUBLAYER_WEIGHT),
                ("tag", self.tag_matches),
            )
            if not matches
        )


@dataclass(frozen=True)
class FilterReadback:
    """Copied comparisons only; native identities and pointers remain private."""

    key_matches: bool
    identifier_matches: bool
    flags: int
    provider_present: bool
    tag_size: int
    tag_matches: bool
    layer_matches: bool
    sublayer_matches: bool
    weight_type: int
    action_type: int
    condition_count: int
    conditions_present: bool
    context_neutral: bool

    @property
    def mismatched_fields(self) -> tuple[str, ...]:
        return tuple(
            name
            for name, matches in (
                ("key", self.key_matches),
                ("identifier", self.identifier_matches),
                ("flags", self.flags == FWPM_FILTER_FLAG_INDEXED),
                ("provider", not self.provider_present),
                ("tag", self.tag_matches),
                ("layer", self.layer_matches),
                ("sublayer", self.sublayer_matches),
                ("weight_type", self.weight_type == 0),
                ("action_type", self.action_type == 0x1001),
                ("condition_count", self.condition_count == 1),
                ("conditions", self.conditions_present),
                ("context", self.context_neutral),
            )
            if not matches
        )


class CameraPolicyError(RuntimeError):
    def __init__(
        self,
        reason: str,
        status: int | None = None,
        *,
        readback: SublayerReadback | FilterReadback | None = None,
    ):
        self.native_status = status
        self.readback = readback
        super().__init__(reason)


@dataclass(frozen=True)
class OwnershipPlan:
    profile: AppContainerPolicy = field(repr=False)
    lifetime: PolicyLifetime
    session: UUID = field(default_factory=uuid4, repr=False)
    sublayer: UUID = field(default_factory=uuid4, repr=False)
    filters: tuple[UUID, ...] = field(
        default_factory=lambda: tuple(uuid4() for _ in LAYERS), repr=False
    )

    def __post_init__(self):
        if not isinstance(self.profile, AppContainerPolicy) or not isinstance(
            self.lifetime, PolicyLifetime
        ):
            raise ValueError("invalid_camera_policy_ownership")
        PackageBlockFilter(AuthorizationLayer.CONNECT_V4, self.profile.sid)
        keys = (self.session, self.sublayer, *self.filters)
        if (
            not isinstance(self.filters, tuple)
            or len(self.filters) != 4
            or any(not isinstance(key, UUID) or key.int == 0 for key in keys)
            or len(set(keys)) != 6
        ):
            raise ValueError("invalid_camera_policy_ownership_keys")


class OwnershipJournal(Protocol):
    """Persistence contract, not a file assertion of native deletion authority.

    planned must durably record all keys before any WFP object creation. The
    adapter supplies the entire binding map before every commit. completed must
    only mark cleanup after all planned filters/sublayer are confirmed absent.
    ProtectedPolicyJournal implements flushed append records/user protection.
    Cross-process recovery/source authentication is not implemented here.
    """

    def planned(self, plan: OwnershipPlan) -> None: ...
    def before_commit(self, plan: OwnershipPlan, records: tuple[FilterRecord, ...]) -> None: ...
    def completed(self, plan: OwnershipPlan) -> None: ...


def native_camera_policy(plan: OwnershipPlan, journal: OwnershipJournal):
    if NATIVE_POLICY_ACTIVATION_BLOCK:
        raise CameraPolicyError("native_camera_policy_activation_blocked")
    return WindowsCameraPolicy(plan, journal, api=bind_native_api())


class WindowsCameraPolicy:
    """One exact profile/owned sublayer; no enumerate, global-option, or ACL APIs.

    API injection is for tests and the consent-gated profile/filter probe. The
    application's native factory still requires the caller's owned plan and journal.
    """

    def __init__(self, plan: OwnershipPlan, journal: OwnershipJournal, *, api):
        if not isinstance(plan, OwnershipPlan):
            raise ValueError("invalid_camera_policy_ownership")
        self.plan, self._journal, self._api = plan, journal, api
        self._handle = c.c_void_p()
        self._opened_once = self._transaction = self._closed = False
        self._objects_possible = False
        self._records: dict[int, FilterRecord] = {}
        self._specifications = tuple(
            PackageBlockFilter(layer, plan.profile.sid) for layer in LAYERS
        )
        numbers = (2, *(int(part) for part in plan.profile.sid.split("-")[4:]))
        self._sid_bytes = (
            bytes([1, len(numbers)])
            + (15).to_bytes(6, "big")
            + b"".join(number.to_bytes(4, "little") for number in numbers)
        )
        self._sid = c.create_string_buffer(self._sid_bytes)
        self._tag_bytes = b"gaze-camera-policy-v1\0" + plan.session.bytes
        self._tag = (c.c_ubyte * len(self._tag_bytes)).from_buffer_copy(self._tag_bytes)

    def validate_preparation(self, profile: AppContainerPolicy) -> None:
        """Validate an unused, same-profile static owner before launching a child."""
        if (
            not isinstance(profile, AppContainerPolicy)
            or self.plan.profile != profile
            or self.plan.lifetime is not PolicyLifetime.NONPERSISTENT
            or self._opened_once
            or self._closed
            or self._handle.value
            or self._transaction
            or self._records
        ):
            raise CameraPolicyError("camera_policy_requires_fresh_same_profile_static_owner")

    def _require_open(self):
        if not self._handle.value or self._closed:
            raise CameraPolicyError("camera_policy_engine_not_open")

    @staticmethod
    def _check(status, reason):
        if status != 0:
            raise CameraPolicyError(reason, status)

    def _open(self, lifetime):
        if self._opened_once or self._closed or lifetime is not self.plan.lifetime:
            raise CameraPolicyError("camera_policy_session_not_reusable_or_lifetime_mismatch")
        self._opened_once = True
        self._journal.planned(self.plan)
        session = Session()
        session.key = Guid.from_uuid(self.plan.session)
        session.display.name = "Gaze Mouse camera policy"
        session.flags = 1 if lifetime is PolicyLifetime.DYNAMIC else 0
        session.transaction_timeout = 500
        self._check(
            self._api.FwpmEngineOpen0(None, 10, None, c.byref(session), c.byref(self._handle)),
            "camera_policy_engine_open_failed",
        )
        self._require_open()

    def open_dynamic(self):
        self._open(PolicyLifetime.DYNAMIC)

    def open_nonpersistent(self):
        self._open(PolicyLifetime.NONPERSISTENT)

    def begin(self):
        self._require_open()
        if self._transaction:
            raise CameraPolicyError("camera_policy_transaction_already_pending")
        self._check(
            self._api.FwpmTransactionBegin0(self._handle, 0),
            "camera_policy_transaction_begin_failed",
        )
        self._transaction = True
        self._objects_possible = True
        with self._get_sublayer() as layer:
            if layer is not None:
                self._validate_sublayer(layer)
                return
        layer = Sublayer()
        layer.key = Guid.from_uuid(self.plan.sublayer)
        layer.display.name = "Gaze Mouse camera only"
        layer.data = Blob(len(self._tag_bytes), self._tag)
        layer.weight = SUBLAYER_WEIGHT
        self._check(
            self._api.FwpmSubLayerAdd0(self._handle, c.byref(layer), None),
            "camera_policy_sublayer_add_failed",
        )

    def _require_transaction(self):
        self._require_open()
        if not self._transaction:
            raise CameraPolicyError("camera_policy_transaction_required")

    def add(self, specification):
        self._require_transaction()
        if specification not in self._specifications or any(
            record.specification == specification for record in self._records.values()
        ):
            raise CameraPolicyError("camera_policy_add_scope_mismatch")
        native = Filter()
        # Request indexing explicitly; readback must match exactly, without
        # masking persistent, disabled, provider-context, or unknown bits.
        native.flags = FWPM_FILTER_FLAG_INDEXED
        native.key = Guid.from_uuid(self.plan.filters[self._specifications.index(specification)])
        native.display.name = "Gaze Mouse camera block"
        native.data = Blob(len(self._tag_bytes), self._tag)
        native.layer = Guid.from_uuid(LAYERS[specification.layer])
        native.sublayer = Guid.from_uuid(self.plan.sublayer)
        condition = Condition()
        condition.key = Guid.from_uuid(PACKAGE_CONDITION)
        condition.value.type = 13  # FWP_SID, from fwptypes.h.
        condition.value.pointer = c.addressof(self._sid)
        native.condition_count, native.conditions = 1, c.pointer(condition)
        native.action.type = 0x1001  # FWP_ACTION_BLOCK | FWP_ACTION_FLAG_TERMINATING.
        # Built-in ALE actions interpret context as operation flags, not arbitrary
        # caller metadata. Ownership nonce remains in providerData and the keys.
        native.context.raw = 0
        identifier = c.c_uint64()
        self._check(
            self._api.FwpmFilterAdd0(self._handle, c.byref(native), None, c.byref(identifier)),
            "camera_policy_filter_add_failed",
        )
        record = FilterRecord(identifier.value, specification)
        if record.identifier in self._records:
            raise CameraPolicyError("duplicate_camera_policy_filter_id")
        self._records[record.identifier] = record
        return record.identifier

    def commit(self):
        self._require_transaction()
        self._journal.before_commit(self.plan, tuple(self._records.values()))
        self._check(
            self._api.FwpmTransactionCommit0(self._handle),
            "camera_policy_transaction_commit_failed",
        )
        self._transaction = False

    def abort(self):
        self._require_open()
        status = self._api.FwpmTransactionAbort0(self._handle)
        if status not in (0, NO_TRANSACTION):
            raise CameraPolicyError("camera_policy_transaction_abort_failed", status)
        self._transaction = False

    @contextmanager
    def _get_filter(self, *, identifier=None, key=None):
        self._require_open()
        result = c.POINTER(Filter)()
        try:
            status = (
                self._api.FwpmFilterGetById0(self._handle, identifier, c.byref(result))
                if key is None
                else self._api.FwpmFilterGetByKey0(
                    self._handle, c.byref(Guid.from_uuid(key)), c.byref(result)
                )
            )
            if status == FILTER_NOT_FOUND:
                if result:
                    raise CameraPolicyError("camera_policy_invalid_missing_filter_reply")
                yield None
                return
            self._check(status, "camera_policy_filter_read_failed")
            if not result:
                raise CameraPolicyError("camera_policy_empty_filter_reply")
            yield result.contents
        finally:
            if result:
                self._api.FwpmFreeMemory0(c.byref(c.cast(result, c.c_void_p)))

    @contextmanager
    def _get_sublayer(self):
        result = c.POINTER(Sublayer)()
        try:
            status = self._api.FwpmSubLayerGetByKey0(
                self._handle, c.byref(Guid.from_uuid(self.plan.sublayer)), c.byref(result)
            )
            if status == SUBLAYER_NOT_FOUND:
                if result:
                    raise CameraPolicyError("camera_policy_invalid_missing_sublayer_reply")
                yield None
                return
            self._check(status, "camera_policy_sublayer_read_failed")
            if not result:
                raise CameraPolicyError("camera_policy_empty_sublayer_reply")
            yield result.contents
        finally:
            if result:
                self._api.FwpmFreeMemory0(c.byref(c.cast(result, c.c_void_p)))

    def _matches_tag(self, blob):
        return (
            blob.size == len(self._tag_bytes)
            and bool(blob.data)
            and c.string_at(blob.data, blob.size) == self._tag_bytes
        )

    def _validate_sublayer(self, layer):
        # Capture only scalars while the RPC allocation is still owned. Do not
        # retain layer/pointers past FwpmFreeMemory0 or relax a failed check.
        readback = SublayerReadback(
            key_matches=layer.key.uuid() == self.plan.sublayer,
            flags=layer.flags,
            provider_present=bool(layer.provider),
            weight=layer.weight,
            tag_size=layer.data.size,
            tag_matches=self._matches_tag(layer.data),
        )
        if readback.mismatched_fields:
            raise CameraPolicyError("camera_policy_sublayer_ownership_mismatch", readback=readback)

    def _validate_filter(self, native, specification, identifier):
        expected_key = self.plan.filters[self._specifications.index(specification)]
        # Copy every comparison before freeing the RPC result. Do not inspect
        # conditions until the complete header/ownership checks have passed.
        readback = FilterReadback(
            key_matches=native.key.uuid() == expected_key,
            identifier_matches=native.identifier == identifier,
            flags=native.flags,
            provider_present=bool(native.provider),
            tag_size=native.data.size,
            tag_matches=self._matches_tag(native.data),
            layer_matches=native.layer.uuid() == LAYERS[specification.layer],
            sublayer_matches=native.sublayer.uuid() == self.plan.sublayer,
            weight_type=native.weight.type,
            action_type=native.action.type,
            condition_count=native.condition_count,
            conditions_present=bool(native.conditions),
            context_neutral=native.context.raw == 0,
        )
        if readback.mismatched_fields:
            raise CameraPolicyError("camera_policy_filter_ownership_mismatch", readback=readback)
        condition = native.conditions[0]
        if (
            condition.key.uuid() != PACKAGE_CONDITION
            or condition.match != 0
            or condition.value.type != 13
            or not condition.value.pointer
            or c.string_at(condition.value.pointer, 8) != self._sid_bytes[:8]
            or c.string_at(condition.value.pointer, len(self._sid_bytes)) != self._sid_bytes
        ):
            raise CameraPolicyError("camera_policy_filter_condition_mismatch")

    def read_filters(self, identifiers):
        self._require_open()
        if (
            not isinstance(identifiers, tuple)
            or any(
                type(identifier) is not int or identifier not in self._records
                for identifier in identifiers
            )
            or len(set(identifiers)) != len(identifiers)
        ):
            raise CameraPolicyError("camera_policy_read_scope_mismatch")
        with self._get_sublayer() as layer:
            if layer is not None:
                self._validate_sublayer(layer)
        result = []
        for identifier in identifiers:
            record = self._records[identifier]
            with self._get_filter(identifier=identifier) as native:
                if native is not None:
                    if layer is None:
                        raise CameraPolicyError("camera_policy_missing_owned_sublayer")
                    self._validate_filter(native, record.specification, identifier)
                    result.append(record)
        return tuple(result)

    def delete_filter(self, record):
        self._require_transaction()
        if not isinstance(record, FilterRecord) or self._records.get(record.identifier) != record:
            raise CameraPolicyError("camera_policy_delete_scope_mismatch")
        with self._get_filter(identifier=record.identifier) as native:
            if native is None:
                return
            self._validate_filter(native, record.specification, record.identifier)
            key = Guid.from_uuid(
                self.plan.filters[self._specifications.index(record.specification)]
            )
            self._check(
                self._api.FwpmFilterDeleteByKey0(self._handle, c.byref(key)),
                "camera_policy_filter_delete_failed",
            )

    def read_owned_filters(self) -> tuple[FilterRecord, ...]:
        """Cleanup inventory of this in-memory owner's four planned keys only.

        Not a recovery entry point for a plan loaded from a file. Known numeric
        IDs are also checked, and unknown bindings become usable only after the
        entire keyed inventory matches the retained ownership metadata.
        """
        if not self._handle.value and not self._objects_possible:
            # A failed journal/open attempt never reached object creation. No
            # native query is needed, and no absence claim about other sessions.
            return ()
        self._require_open()
        if self._transaction:
            raise CameraPolicyError("camera_policy_inventory_requires_no_transaction")
        if self._records:
            self.read_filters(tuple(self._records))
        with self._get_sublayer() as layer:
            has_sublayer = layer is not None
            if has_sublayer:
                self._validate_sublayer(layer)
        known = {record.specification: record for record in self._records.values()}
        observed = []
        for key, specification in zip(self.plan.filters, self._specifications, strict=True):
            with self._get_filter(key=key) as native:
                if native is None:
                    continue
                if not has_sublayer:
                    raise CameraPolicyError("camera_policy_missing_owned_sublayer")
                record = FilterRecord(native.identifier, specification)
                self._validate_filter(native, specification, record.identifier)
                if specification in known and known[specification] != record:
                    raise CameraPolicyError("camera_policy_inventory_binding_changed")
                if any(item.identifier == record.identifier for item in observed):
                    raise CameraPolicyError("camera_policy_inventory_duplicate_id")
                observed.append(record)
        self._records.update((record.identifier, record) for record in observed)
        return tuple(observed)

    def remove_owned_filters_and_close(self):
        """Explicit cleanup for a no-worker trial, not worker shutdown authority.

        A production caller must stop its worker first. A failure retains this
        live owner and any transaction for a subsequent explicit retry.
        """
        if self._closed:
            return
        if self._handle.value:
            if self._transaction:
                self.abort()
            records = self.read_owned_filters()
            if records:
                self.begin()
                for record in records:
                    self.delete_filter(record)
                self.commit()
            if self.read_owned_filters():
                raise CameraPolicyError("camera_policy_filter_removal_unconfirmed")
        self.close()

    def close(self):
        if self._closed:
            return
        if not self._handle.value:
            self._closed = True
            return
        if self._transaction:
            self.abort()
        if self.plan.lifetime is PolicyLifetime.NONPERSISTENT:
            # Never silently orphan committed static filters, even if Add's
            # output was invalid or a commit reply was lost. Query planned keys.
            for key in self.plan.filters:
                with self._get_filter(key=key) as native:
                    if native is not None:
                        raise CameraPolicyError("camera_policy_filters_still_present")
            with self._get_sublayer() as layer:
                if layer is not None:
                    self._validate_sublayer(layer)
            if layer is not None:
                self.begin()
                self._check(
                    self._api.FwpmSubLayerDeleteByKey0(
                        self._handle, c.byref(Guid.from_uuid(self.plan.sublayer))
                    ),
                    "camera_policy_sublayer_delete_failed",
                )
                self.commit()
            with self._get_sublayer() as remaining:
                if remaining is not None:
                    raise CameraPolicyError("camera_policy_sublayer_removal_unconfirmed")
            self._journal.completed(self.plan)
        self._check(self._api.FwpmEngineClose0(self._handle), "camera_policy_engine_close_failed")
        self._handle.value = None
        self._closed = True
