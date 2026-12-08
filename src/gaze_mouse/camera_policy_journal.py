"""Protected append-only recovery metadata; never authority to mutate WFP objects.

Native activation still needs a trusted directory/runtime and recovery validation.
DPAPI user protection cannot authenticate the application against another process
running as that same user, or detect rollback of the entire journal directory.
"""

import ctypes as c
import hashlib
import json
import os
import stat
import threading
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from .camera_network_policy_design import AuthorizationLayer, FilterRecord, PackageBlockFilter
from .windows_camera_policy import CameraPolicyError, OwnershipPlan
from .windows_policy_types import Blob

MAX_RECORD_BYTES = 65536
MAX_RECORDS = 128
_DOMAIN = b"GazeMouse.camera-policy-journal.v1\0"


class JournalPhase(StrEnum):
    PLANNED = "planned"
    PRECOMMIT = "precommit"
    COMPLETE = "complete"


class JournalCodec(Protocol):
    def protect(self, data: bytes, context: bytes) -> bytes: ...
    def unprotect(self, data: bytes, context: bytes) -> bytes: ...


class WindowsJournalCodec:
    """DPAPI current-user scope, noninteractive; construction only binds APIs."""

    def __init__(self, *, api=None, kernel=None):
        self._pending_free = []
        self._api = api if api is not None else c.WinDLL("crypt32", use_last_error=True)
        self._kernel = kernel if kernel is not None else c.WinDLL("kernel32", use_last_error=True)
        for name, description in (
            ("CryptProtectData", c.c_wchar_p),
            ("CryptUnprotectData", c.c_void_p),
        ):
            function = getattr(self._api, name)
            function.restype = c.c_int32
            function.argtypes = [
                c.POINTER(Blob),
                description,
                c.POINTER(Blob),
                c.c_void_p,
                c.c_void_p,
                c.c_uint32,
                c.POINTER(Blob),
            ]
        self._kernel.LocalFree.restype = c.c_void_p
        self._kernel.LocalFree.argtypes = [c.c_void_p]

    def _transform(self, data, context, *, decrypt):
        if self._pending_free:
            raise CameraPolicyError("camera_journal_crypto_cleanup_pending")
        if (
            type(data) is not bytes
            or not 0 < len(data) <= MAX_RECORD_BYTES
            or type(context) is not bytes
            or len(context) != len(_DOMAIN) + 16
            or not context.startswith(_DOMAIN)
        ):
            raise ValueError("invalid_camera_journal_blob")
        input_buffer = (c.c_ubyte * len(data)).from_buffer_copy(data)
        entropy_buffer = (c.c_ubyte * len(context)).from_buffer_copy(context)
        source, entropy, result = (
            Blob(len(data), input_buffer),
            Blob(len(context), entropy_buffer),
            Blob(),
        )
        function = self._api.CryptUnprotectData if decrypt else self._api.CryptProtectData
        try:
            # No machine-wide flag, audit flag, prompt, or unprotect description.
            if not function(
                c.byref(source), None, c.byref(entropy), None, None, 1, c.byref(result)
            ):
                raise CameraPolicyError("camera_journal_crypto_failed", c.get_last_error())
            if not result.data or not 0 < result.size <= MAX_RECORD_BYTES:
                raise CameraPolicyError("camera_journal_crypto_reply_invalid")
            return c.string_at(result.data, result.size)
        finally:
            try:
                if result.data:
                    address = c.cast(result.data, c.c_void_p)
                    if 0 < result.size <= MAX_RECORD_BYTES:
                        c.memset(address, 0, result.size)
                    if self._kernel.LocalFree(address):
                        self._pending_free.append(address)
                        raise CameraPolicyError("camera_journal_crypto_free_failed")
            finally:
                c.memset(input_buffer, 0, len(data))

    def protect(self, data: bytes, context: bytes) -> bytes:
        envelope = _DOMAIN + hashlib.sha256(data).digest() + data
        return self._transform(envelope, context, decrypt=False)

    def unprotect(self, data: bytes, context: bytes) -> bytes:
        envelope = self._transform(data, context, decrypt=True)
        offset = len(_DOMAIN) + 32
        if (
            not envelope.startswith(_DOMAIN)
            or len(envelope) <= offset
            or envelope[len(_DOMAIN) : offset] != hashlib.sha256(envelope[offset:]).digest()
        ):
            raise CameraPolicyError("camera_journal_integrity_failed")
        return envelope[offset:]

    def close(self):
        while self._pending_free:
            address = self._pending_free[0]
            if self._kernel.LocalFree(address):
                raise CameraPolicyError("camera_journal_crypto_free_failed")
            self._pending_free.pop(0)


@dataclass(frozen=True)
class PolicyJournalRecord:
    sequence: int
    phase: JournalPhase
    bindings: tuple[FilterRecord, ...] = field(repr=False)


def _bindings(plan, records):
    if (
        not isinstance(records, tuple)
        or len(records) > 4
        or any(not isinstance(record, FilterRecord) for record in records)
        or len({record.identifier for record in records}) != len(records)
        or len({record.specification.layer for record in records}) != len(records)
        or any(record.specification.package_sid != plan.profile.sid for record in records)
    ):
        raise ValueError("invalid_camera_journal_bindings")
    return tuple(
        sorted(
            records, key=lambda record: list(AuthorizationLayer).index(record.specification.layer)
        )
    )


def _plan_body(plan):
    return {
        "session": str(plan.session),
        "sublayer": str(plan.sublayer),
        "filters": [str(key) for key in plan.filters],
        "profile": plan.profile.sid,
        "lifetime": plan.lifetime.value,
    }


class ProtectedPolicyJournal:
    """Single-owner append log in a caller-provisioned directory; no deletion APIs.

    Each exclusive new record is flushed before its caller can perform a native
    operation. Partial records are preserved and block further progress. This
    is process-crash preparation, not tested power-loss durability or directory
    trust: native activation must not rely on lstat checks against hostile races.
    """

    def __init__(self, directory: Path, codec: JournalCodec):
        if not isinstance(directory, Path) or not directory.is_absolute():
            raise ValueError("camera_journal_requires_absolute_directory")
        self._directory, self._codec = directory, codec
        self._plan = None
        self._phase = None
        self._records: tuple[FilterRecord, ...] = ()
        self._sequence, self._previous = 0, ""
        self._lock = threading.RLock()
        self._check_directory()

    def _check_directory(self):
        for path in (self._directory, *self._directory.parents):
            info = path.lstat()
            if (
                not stat.S_ISDIR(info.st_mode)
                or stat.S_ISLNK(info.st_mode)
                or getattr(info, "st_file_attributes", 0) & 0x400
            ):
                raise ValueError("camera_journal_directory_rejected")

    def _path(self, plan, sequence):
        return self._directory / f"{plan.session.hex}.{sequence:06d}.dpapi"

    def _append(self, plan, phase, records):
        self._check_directory()
        if self._sequence >= MAX_RECORDS:
            raise ValueError("camera_journal_record_limit")
        body = {
            "version": 1,
            "plan": _plan_body(plan),
            "sequence": self._sequence,
            "previous": self._previous,
            "phase": phase.value,
            "bindings": [
                [record.identifier, record.specification.layer.value] for record in records
            ],
        }
        raw = json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")
        encrypted = self._codec.protect(raw, _DOMAIN + plan.session.bytes)
        if type(encrypted) is not bytes or not 0 < len(encrypted) <= MAX_RECORD_BYTES:
            raise ValueError("invalid_camera_journal_protected_record")
        # Exclusive creation prevents overwrite of earlier evidence or a second
        # owner. Never remove a partial record if write/flush/close fails.
        with self._path(plan, self._sequence).open("xb") as stream:
            if stream.write(encrypted) != len(encrypted):
                raise OSError("camera_journal_incomplete_write")
            stream.flush()
            os.fsync(stream.fileno())
        self._plan, self._phase, self._records = plan, phase, records
        self._sequence += 1
        self._previous = hashlib.sha256(raw).hexdigest()

    def planned(self, plan: OwnershipPlan) -> None:
        with self._lock:
            if not isinstance(plan, OwnershipPlan) or self._plan is not None:
                raise ValueError("camera_journal_plan_not_reusable")
            self._append(plan, JournalPhase.PLANNED, ())

    def before_commit(self, plan: OwnershipPlan, records: tuple[FilterRecord, ...]) -> None:
        with self._lock:
            if (
                not isinstance(plan, OwnershipPlan)
                or self._plan != plan
                or self._phase is JournalPhase.COMPLETE
            ):
                raise ValueError("camera_journal_plan_mismatch_or_complete")
            records = _bindings(plan, records)
            if not set(self._records).issubset(records):
                raise ValueError("camera_journal_binding_changed")
            self._append(plan, JournalPhase.PRECOMMIT, records)

    def completed(self, plan: OwnershipPlan) -> None:
        with self._lock:
            if not isinstance(plan, OwnershipPlan) or self._plan != plan:
                raise ValueError("camera_journal_plan_mismatch")
            if self._phase is not JournalPhase.COMPLETE:
                self._append(plan, JournalPhase.COMPLETE, self._records)

    def read(self, plan: OwnershipPlan) -> tuple[PolicyJournalRecord, ...]:
        """Metadata only; the caller must independently verify native ownership.

        No importing plans from a file, WFP calls, automatic cleanup, or resuming
        from persisted phase. Whole-directory deletion/replay is not detected.
        """
        with self._lock:
            if not isinstance(plan, OwnershipPlan):
                raise ValueError("invalid_camera_journal_plan")
            self._check_directory()
            names = {
                path.name
                for path in self._directory.iterdir()
                if path.name.startswith(plan.session.hex + ".")
            }
            if not names or len(names) > MAX_RECORDS:
                raise ValueError("camera_journal_record_count_rejected")
            expected = {self._path(plan, index).name for index in range(len(names))}
            if names != expected:
                raise ValueError("camera_journal_sequence_gap_or_filename_invalid")
            result, previous, last_records = [], "", ()
            for sequence in range(len(names)):
                path = self._path(plan, sequence)
                info = path.lstat()
                if (
                    not stat.S_ISREG(info.st_mode)
                    or info.st_nlink != 1
                    or getattr(info, "st_file_attributes", 0) & 0x400
                    or not 0 < info.st_size <= MAX_RECORD_BYTES
                ):
                    raise ValueError("camera_journal_file_rejected")
                with path.open("rb") as stream:
                    encrypted = stream.read(MAX_RECORD_BYTES + 1)
                    current = os.fstat(stream.fileno())
                    if any(
                        getattr(current, name) != getattr(info, name)
                        for name in (
                            "st_dev",
                            "st_ino",
                            "st_mode",
                            "st_nlink",
                            "st_size",
                            "st_mtime_ns",
                        )
                    ):
                        raise ValueError("camera_journal_file_changed")
                if len(encrypted) != info.st_size:
                    raise ValueError("camera_journal_file_changed")
                raw = self._codec.unprotect(encrypted, _DOMAIN + plan.session.bytes)
                if type(raw) is not bytes or not 0 < len(raw) <= MAX_RECORD_BYTES:
                    raise ValueError("invalid_camera_journal_plaintext")
                body = json.loads(raw)
                if (
                    not isinstance(body, dict)
                    or set(body) != {"version", "plan", "sequence", "previous", "phase", "bindings"}
                    or type(body["version"]) is not int
                    or body["version"] != 1
                    or type(body["sequence"]) is not int
                    or body["sequence"] != sequence
                    or body["plan"] != _plan_body(plan)
                    or body["previous"] != previous
                ):
                    raise ValueError("camera_journal_record_mismatch")
                phase = JournalPhase(body["phase"])
                if (
                    (sequence == 0 and phase is not JournalPhase.PLANNED)
                    or (sequence > 0 and phase is JournalPhase.PLANNED)
                    or (result and result[-1].phase is JournalPhase.COMPLETE)
                    or not isinstance(body["bindings"], list)
                    or len(body["bindings"]) > 4
                ):
                    raise ValueError("camera_journal_phase_or_bindings_invalid")
                records = []
                for binding in body["bindings"]:
                    if not isinstance(binding, list) or len(binding) != 2:
                        raise ValueError("invalid_camera_journal_bindings")
                    records.append(
                        FilterRecord(
                            binding[0],
                            PackageBlockFilter(AuthorizationLayer(binding[1]), plan.profile.sid),
                        )
                    )
                records = _bindings(plan, tuple(records))
                if (
                    (sequence == 0 and records)
                    or not set(last_records).issubset(records)
                    or (phase is JournalPhase.COMPLETE and records != last_records)
                ):
                    raise ValueError("camera_journal_binding_changed")
                result.append(PolicyJournalRecord(sequence, phase, records))
                previous, last_records = hashlib.sha256(raw).hexdigest(), records
            return tuple(result)
