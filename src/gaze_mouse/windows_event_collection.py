"""Explicit diagnostic-only WFP collection lease; never changes firewall policy."""

import ctypes as c
import json
import os
from contextlib import contextmanager
from ctypes import wintypes as w
from datetime import UTC, datetime
from pathlib import Path

from .wfp_guard import RecoveryGuard, RecoveryGuardError


class EventCollectionError(RuntimeError):
    """A collection setting or its restoration could not be verified."""

    def __init__(self, reason: str, *, native_status: int | None = None):
        if native_status is not None and (
            type(native_status) is not int or not 0 < native_status < 2**32
        ):
            raise ValueError("invalid_event_collection_native_status")
        self.native_status = native_status
        super().__init__(reason)


class _ValueUnion(c.Union):
    _fields_ = [("uint32", w.DWORD), ("pointer", c.c_void_p)]


class _FwpValue(c.Structure):
    _anonymous_ = ("value",)
    _fields_ = [("type", c.c_int), ("value", _ValueUnion)]


class _EventEngine:
    def __init__(self):
        self.handle = w.HANDLE()
        self.api = c.WinDLL("fwpuclnt", use_last_error=True)
        for name, arguments in (
            (
                "FwpmEngineOpen0",
                [w.LPCWSTR, w.DWORD, c.c_void_p, c.c_void_p, c.POINTER(w.HANDLE)],
            ),
            ("FwpmEngineClose0", [w.HANDLE]),
            ("FwpmEngineGetOption0", [w.HANDLE, c.c_int, c.POINTER(c.POINTER(_FwpValue))]),
            ("FwpmEngineSetOption0", [w.HANDLE, c.c_int, c.POINTER(_FwpValue)]),
        ):
            function = getattr(self.api, name)
            function.argtypes, function.restype = arguments, w.DWORD
        self.api.FwpmFreeMemory0.argtypes = [c.POINTER(c.c_void_p)]
        self.api.FwpmFreeMemory0.restype = None

    def __enter__(self):
        # Non-dynamic engine: SetOption is forbidden in dynamic sessions/transactions.
        status = self.api.FwpmEngineOpen0(None, 10, None, None, c.byref(self.handle))
        if status != 0 or not self.handle.value:
            if self.handle.value:
                self.api.FwpmEngineClose0(self.handle)
            raise EventCollectionError("event_engine_open_failed", native_status=status or None)
        return self

    def __exit__(self, *args):
        status = self.api.FwpmEngineClose0(self.handle)
        if status != 0:
            raise EventCollectionError("event_engine_close_failed", native_status=status)

    def _read_uint32(self, option: int) -> int:
        value = c.POINTER(_FwpValue)()
        try:
            status = self.api.FwpmEngineGetOption0(self.handle, option, c.byref(value))
            if status != 0 or not value:
                raise EventCollectionError(
                    "event_collection_read_failed", native_status=status or None
                )
            if value.contents.type != 3:
                raise EventCollectionError("invalid_event_collection_value")
            return value.contents.uint32
        finally:
            if value:
                self.api.FwpmFreeMemory0(c.byref(c.cast(value, c.c_void_p)))

    def read(self) -> int:
        value = self._read_uint32(0)
        if value not in (0, 1):
            raise EventCollectionError("invalid_event_collection_value")
        return value

    def read_keywords(self) -> int:
        return self._read_uint32(1)

    def set(self, enabled: int):
        if type(enabled) is not int or enabled not in (0, 1):
            raise ValueError("invalid_event_collection_value")
        self._set_uint32(0, enabled)

    def set_keywords(self, keywords: int):
        self._set_uint32(1, keywords)

    def _set_uint32(self, option: int, number: int):
        if type(number) is not int or not 0 <= number < 2**32:
            raise ValueError("invalid_event_collection_value")
        value = _FwpValue(type=3)
        value.uint32 = number
        status = self.api.FwpmEngineSetOption0(self.handle, option, c.byref(value))
        if status != 0:
            raise EventCollectionError("event_collection_write_failed", native_status=status)


def _record(path: Path, mode: str, record: dict):
    with path.open(mode, encoding="utf-8") as output:
        output.write(json.dumps({"time": datetime.now(UTC).isoformat(), **record}) + "\n")
        output.flush()
        os.fsync(output.fileno())


class TemporaryEventCollection:
    """Snapshot before mutation and verify restoration, including failed enable/body."""

    def __init__(self, *, capability_drops: bool = False):
        if type(capability_drops) is not bool:
            raise ValueError("invalid_capability_drop_request")
        self.capability_drops = capability_drops
        self._used = False
        self.report = {
            "option": "FWPM_ENGINE_COLLECT_NET_EVENTS",
            "change_attempted": False,
            "setting_changed": False,
            "enabled_verified": False,
            "restored_verified": False,
            "capability_drops_requested": capability_drops,
            "keyword_change_attempted": False,
            "keywords_changed": False,
        }

    @contextmanager
    def enabled(self, journal: Path):
        if self._used:
            raise EventCollectionError("event_collection_lease_cannot_be_reused")
        self._used = True
        journal = journal.absolute()
        if any(path.is_symlink() or path.is_junction() for path in (journal, *journal.parents)):
            raise ValueError("use_unlinked_collection_journal")
        with _EventEngine() as engine:
            original = engine.read()
            original_keywords = engine.read_keywords()
            self.report["original_value"] = original
            self.report["original_keywords"] = original_keywords
            self.report["capability_drop_events_enabled"] = bool(original_keywords & 4)
            # Engine options persist across reboot. Record recovery information durably
            # before changing the setting; preserve existing journals with exclusive create.
            _record(
                journal,
                "x",
                {
                    "state": "snapshot",
                    "original_value": original,
                    "original_keywords": original_keywords,
                },
            )
            self.report["journal"] = str(journal)
            guard = None
            try:
                if original == 0 or self.capability_drops and not original_keywords & 4:
                    guard = RecoveryGuard()
                    self.report["recovery_guard"] = guard.report
                    guard.start(
                        {
                            "original_value": original,
                            "original_keywords": original_keywords,
                            "restore_collection": original == 0,
                            "restore_keywords": self.capability_drops
                            and not bool(original_keywords & 4),
                        }
                    )
                if original == 0:
                    guard.ensure_active()
                    self.report["change_attempted"] = True
                    engine.set(1)
                    self.report["setting_changed"] = True
                if self.capability_drops and not original_keywords & 4:
                    guard.ensure_active()
                    self.report["keyword_change_attempted"] = True
                    engine.set_keywords(original_keywords | 4)
                    self.report["keywords_changed"] = True
                if engine.read() != 1:
                    raise EventCollectionError("event_collection_enable_unverified")
                current_keywords = engine.read_keywords()
                expected_keywords = (
                    original_keywords | 4 if self.capability_drops else original_keywords
                )
                if current_keywords != expected_keywords:
                    raise EventCollectionError("event_keywords_enable_unverified")
                self.report["capability_drop_events_enabled"] = bool(current_keywords & 4)
                self.report["enabled_verified"] = True
                _record(journal, "a", {"state": "enabled"})
                yield self.report
                if guard is not None:
                    guard.ensure_active()
            finally:
                errors = []
                # Try both restorations even if one fails. Preserve every unrelated bit.
                for attempted, restore, previous in (
                    (
                        self.report["keyword_change_attempted"],
                        engine.set_keywords,
                        original_keywords,
                    ),
                    (self.report["change_attempted"], engine.set, original),
                ):
                    if attempted:
                        try:
                            restore(previous)
                        except OSError, EventCollectionError:
                            errors.append("setting_restore_write_failed")
                if guard is not None:
                    try:
                        guard.close()
                    except OSError, RecoveryGuardError:
                        errors.append("recovery_guard_unverified")
                try:
                    final = engine.read()
                    self.report["final_value"] = final
                    final_keywords = engine.read_keywords()
                    self.report["final_keywords"] = final_keywords
                    if final != original or final_keywords != original_keywords or errors:
                        raise EventCollectionError("event_collection_restore_unverified")
                    self.report["restored_verified"] = True
                except (OSError, EventCollectionError) as error:
                    self.report["restore_error"] = (
                        str(error)
                        if isinstance(error, EventCollectionError)
                        else "event_collection_restore_os_error"
                    )
                    raise EventCollectionError("event_collection_restore_failed") from error
                finally:
                    _record(journal, "a", {"state": "finished", **self.report})
