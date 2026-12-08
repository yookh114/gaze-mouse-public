import ctypes as c
import json
from types import SimpleNamespace

import pytest

from gaze_mouse import windows_event_collection as collection


@pytest.fixture(autouse=True)
def fake_recovery_guard(monkeypatch):
    class Guard:
        def __init__(self):
            self.report = {"mock": True}

        def start(self, snapshot):
            pass

        def close(self):
            pass

        def ensure_active(self):
            pass

    monkeypatch.setattr(collection, "RecoveryGuard", Guard)


@pytest.mark.parametrize("original", [0, 1])
@pytest.mark.parametrize("body_error", [False, True])
def test_snapshot_enable_and_restore_even_when_probe_fails(
    monkeypatch, tmp_path, original, body_error
):
    events = []
    journal = tmp_path / "collection.jsonl"

    class Engine:
        value = original

        def read_keywords(self):
            return 0

        def set_keywords(self, value):
            pytest.fail("No keyword writes without separate opt-in")

        def __enter__(self):
            events.append("open")
            return self

        def __exit__(self, *args):
            events.append("close")

        def read(self):
            events.append(("read", self.value))
            return self.value

        def set(self, value):
            saved = json.loads(journal.read_text(encoding="utf-8").splitlines()[0])
            assert saved["original_value"] == original and saved["state"] == "snapshot"
            events.append(("set", value))
            self.value = value

    monkeypatch.setattr(collection, "_EventEngine", Engine)
    lease = collection.TemporaryEventCollection()

    def run():
        with lease.enabled(journal):
            events.append("probe")
            if body_error:
                raise RuntimeError("probe_failed")

    if body_error:
        with pytest.raises(RuntimeError, match="probe_failed"):
            run()
    else:
        run()
    assert events == (
        ["open", ("read", original)]
        + ([("set", 1)] if original == 0 else [])
        + [("read", 1), "probe"]
        + ([("set", 0)] if original == 0 else [])
        + [("read", original), "close"]
    )
    expected = {
        "option": "FWPM_ENGINE_COLLECT_NET_EVENTS",
        "change_attempted": original == 0,
        "setting_changed": original == 0,
        "enabled_verified": True,
        "restored_verified": True,
        "original_value": original,
        "original_keywords": 0,
        "final_keywords": 0,
        "capability_drops_requested": False,
        "keyword_change_attempted": False,
        "keywords_changed": False,
        "capability_drop_events_enabled": False,
        "final_value": original,
        "journal": str(journal),
    }
    if original == 0:
        expected["recovery_guard"] = {"mock": True}
    assert lease.report == expected
    assert [json.loads(line)["state"] for line in journal.read_text().splitlines()] == [
        "snapshot",
        "enabled",
        "finished",
    ]


@pytest.mark.parametrize("fault", ["enable", "verify_enable", "restore", "verify_restore"])
def test_partial_write_and_verification_failures_restore_or_fail_closed(
    monkeypatch, tmp_path, fault
):
    events = []

    class Engine:
        value = 0

        def read_keywords(self):
            return 0

        def set_keywords(self, value):
            pytest.fail("No keyword writes")

        def __enter__(self):
            return self

        def __exit__(self, *args):
            events.append("close")

        def read(self):
            return self.value

        def set(self, value):
            events.append(value)
            # Simulate an operation changing the setting before returning failure.
            self.value = 0 if value == 1 and fault == "verify_enable" else value
            if fault == "verify_restore" and value == 0:
                self.value = 1
            if fault == "enable" and value == 1 or fault == "restore" and value == 0:
                raise collection.EventCollectionError("write_failed")

    monkeypatch.setattr(collection, "_EventEngine", Engine)
    lease = collection.TemporaryEventCollection()
    with pytest.raises(collection.EventCollectionError):
        with lease.enabled(tmp_path / "collection.jsonl"):
            if fault in ("enable", "verify_enable"):
                pytest.fail("Failed enable must not run network probes")
    assert events == [1, 0, "close"]
    assert lease.report["restored_verified"] is (fault in ("enable", "verify_enable"))
    if fault in ("restore", "verify_restore"):
        assert "restore_error" in lease.report


def test_existing_journal_preserved_without_any_setting_change(monkeypatch, tmp_path):
    path = tmp_path / "existing.jsonl"
    path.write_text("original evidence", encoding="utf-8")
    events = []
    engine = SimpleNamespace(
        read=lambda: 0, read_keywords=lambda: 0, set=lambda *args: pytest.fail("No setting writes")
    )

    class Engine:
        def __enter__(self):
            return engine

        def __exit__(self, *args):
            events.append("close")

    monkeypatch.setattr(collection, "_EventEngine", Engine)
    with pytest.raises(FileExistsError):
        with collection.TemporaryEventCollection().enabled(path):
            pytest.fail("No probe")
    assert path.read_text(encoding="utf-8") == "original evidence" and events == ["close"]


@pytest.mark.parametrize("fault", ["open", "read", "null", "type", "range", "set", "close", None])
def test_native_contract_exact_option_and_all_returned_memory_freed(monkeypatch, fault):
    events = []
    value = collection._FwpValue(type=4 if fault == "type" else 3)
    value.uint32 = 2 if fault == "range" else 0

    class Function:
        def __init__(self, name):
            self.name = name

        def __call__(self, *args):
            events.append(self.name)
            if self.name == "FwpmEngineOpen0":
                assert args[:4] == (None, 10, None, None)
                args[-1]._obj.value = 7
                return 5 if fault == "open" else 0
            if self.name == "FwpmEngineGetOption0":
                assert args[0].value == 7 and args[1] == 0
                if fault != "null":
                    c.cast(args[2], c.POINTER(c.POINTER(collection._FwpValue)))[0] = c.pointer(
                        value
                    )
                return 5 if fault == "read" else 0
            if self.name == "FwpmEngineSetOption0":
                assert args[0].value == 7 and args[1] == 0
                assert args[2]._obj.type == 3 and args[2]._obj.uint32 == 1
                return 5 if fault == "set" else 0
            if self.name == "FwpmEngineClose0":
                return 5 if fault == "close" else 0
            assert args[0]._obj.value == c.addressof(value)

    api = SimpleNamespace(
        **{
            name: Function(name)
            for name in (
                "FwpmEngineOpen0",
                "FwpmEngineGetOption0",
                "FwpmEngineSetOption0",
                "FwpmEngineClose0",
                "FwpmFreeMemory0",
            )
        }
    )
    monkeypatch.setattr(collection.c, "WinDLL", lambda *args, **kwargs: api)

    def run():
        with collection._EventEngine() as engine:
            assert engine.read() == 0
            engine.set(1)

    if fault:
        with pytest.raises(collection.EventCollectionError) as failed:
            run()
        assert failed.value.native_status == (
            5 if fault in ("open", "read", "set", "close") else None
        )
    else:
        run()
    assert events[-1] == "FwpmEngineClose0"
    assert events.count("FwpmFreeMemory0") == (0 if fault in ("open", "null") else 1)


@pytest.mark.parametrize("status", [True, False, 0, -1, 2**32, "5", 5.0])
def test_invalid_native_status_is_not_misrepresented_as_a_windows_failure(status):
    with pytest.raises(ValueError, match="invalid_event_collection_native_status"):
        collection.EventCollectionError("event_collection_read_failed", native_status=status)


def test_native_status_preserves_high_dword_and_legacy_exception_message():
    error = collection.EventCollectionError(
        "event_collection_read_failed", native_status=0x80320001
    )
    assert str(error) == "event_collection_read_failed"
    assert error.args == ("event_collection_read_failed",)
    assert error.native_status == 0x80320001
    assert collection.EventCollectionError("old_reason").native_status is None


@pytest.mark.parametrize("value", [True, False, 2, -1, "1", None])
def test_invalid_write_rejected_before_native_call(value):
    engine = object.__new__(collection._EventEngine)
    with pytest.raises(ValueError, match="invalid_event_collection_value"):
        engine.set(value)


def test_journal_write_failure_after_enable_still_restores(monkeypatch, tmp_path):
    events = []
    engine = SimpleNamespace(
        read=lambda: 1 if events == [1] else 0, set=lambda value: events.append(value)
    )
    engine.read_keywords = lambda: 0
    engine.set_keywords = lambda value: pytest.fail("No keyword writes")

    class Engine:
        def __enter__(self):
            return engine

        def __exit__(self, *args):
            events.append("close")

    original_record = collection._record

    def record(path, mode, data):
        if data["state"] == "enabled":
            raise OSError("journal_write_failed")
        original_record(path, mode, data)

    monkeypatch.setattr(collection, "_EventEngine", Engine)
    monkeypatch.setattr(collection, "_record", record)
    lease = collection.TemporaryEventCollection()
    with pytest.raises(OSError, match="journal_write_failed"):
        with lease.enabled(tmp_path / "journal.jsonl"):
            pytest.fail("No probe")
    assert events == [1, 0, "close"] and lease.report["restored_verified"]


@pytest.mark.parametrize("bits", [0, 3, 4, 12, 20])
def test_keyword_read_is_read_only_and_returns_full_bitmask(monkeypatch, bits):
    value = collection._FwpValue(type=3)
    value.uint32 = bits
    events = []

    def get(handle, option, pointer):
        assert handle == 7 and option == 1
        c.cast(pointer, c.POINTER(c.POINTER(collection._FwpValue)))[0] = c.pointer(value)
        events.append("read_keywords")
        return 0

    def free(pointer):
        assert pointer._obj.value == c.addressof(value)
        events.append("free")

    engine = object.__new__(collection._EventEngine)
    engine.handle = 7
    engine.api = SimpleNamespace(FwpmEngineGetOption0=get, FwpmFreeMemory0=free)
    assert engine.read_keywords() == bits and events == ["read_keywords", "free"]


@pytest.mark.parametrize("exception", [KeyboardInterrupt, SystemExit])
def test_interrupts_restore_setting_before_propagation(monkeypatch, tmp_path, exception):
    writes = []
    engine = SimpleNamespace(
        read=lambda: 1 if writes == [1] else 0,
        read_keywords=lambda: 4,
        set=lambda value: writes.append(value),
    )
    engine.set_keywords = lambda value: pytest.fail("No keyword writes")

    class Engine:
        def __enter__(self):
            return engine

        def __exit__(self, *args):
            pass

    monkeypatch.setattr(collection, "_EventEngine", Engine)
    lease = collection.TemporaryEventCollection()
    with pytest.raises(exception):
        with lease.enabled(tmp_path / "journal.jsonl"):
            raise exception()
    assert writes == [1, 0] and lease.report["restored_verified"]
    assert lease.report["capability_drop_events_enabled"]


@pytest.mark.parametrize("original", [0, 1])
@pytest.mark.parametrize("keywords", [0, 3, 4, 20])
@pytest.mark.parametrize(
    "failure", [None, "keyword_enable", "keyword_verify", "keyword_restore", "probe"]
)
def test_separate_opt_in_only_adds_drop_bit_and_restores_both_settings(
    monkeypatch, tmp_path, original, keywords, failure
):
    writes = []
    journal = tmp_path / "collection.jsonl"

    class Engine:
        value = original
        bits = keywords

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self):
            return self.value

        def read_keywords(self):
            return self.bits

        def set(self, value):
            writes.append(("collection", value))
            self.value = value

        def set_keywords(self, value):
            snapshot = json.loads(journal.read_text().splitlines()[0])
            assert (snapshot["original_value"], snapshot["original_keywords"]) == (
                original,
                keywords,
            )
            writes.append(("keywords", value))
            self.bits = value
            if value != keywords:
                if failure == "keyword_verify":
                    self.bits = keywords
                if failure == "keyword_enable":
                    raise collection.EventCollectionError("keyword_enable_failed")
            elif failure == "keyword_restore":
                raise collection.EventCollectionError("keyword_restore_failed")

    engine = Engine()
    monkeypatch.setattr(collection, "_EventEngine", lambda: engine)
    lease = collection.TemporaryEventCollection(capability_drops=True)

    def run():
        with lease.enabled(journal):
            assert engine.value == 1 and engine.bits == keywords | 4
            if failure in ("keyword_enable", "keyword_verify") and not keywords & 4:
                pytest.fail("No probe after failed keyword enable")
            if failure == "probe":
                raise RuntimeError("probe_failed")

    failed = failure == "probe" or failure is not None and not keywords & 4
    if failed:
        with pytest.raises(RuntimeError):
            run()
    else:
        run()
    assert (engine.value, engine.bits) == (original, keywords)
    assert lease.report["restored_verified"] is not (
        failure == "keyword_restore" and not keywords & 4
    )
    assert writes == (
        ([("collection", 1)] if original == 0 else [])
        + ([("keywords", keywords | 4), ("keywords", keywords)] if not keywords & 4 else [])
        + ([("collection", original)] if original == 0 else [])
    )


@pytest.mark.parametrize("keywords", [True, -1, 2**32, None, "4"])
def test_invalid_keyword_write_never_reaches_native_api(keywords):
    with pytest.raises(ValueError):
        object.__new__(collection._EventEngine).set_keywords(keywords)


def test_keyword_write_uses_only_option_one_uint32():
    calls = []

    def write(handle, option, pointer):
        calls.append((handle, option, pointer._obj.type, pointer._obj.uint32))
        return 0

    engine = object.__new__(collection._EventEngine)
    engine.handle = 7
    engine.api = SimpleNamespace(FwpmEngineSetOption0=write)
    engine.set_keywords(3 | 4)
    assert calls == [(7, 1, 3, 7)]


@pytest.mark.parametrize("value", [0, 1, None, "yes"])
def test_non_boolean_capability_request_rejected(value):
    with pytest.raises(ValueError, match="invalid_capability_drop_request"):
        collection.TemporaryEventCollection(capability_drops=value)


def test_used_collection_lease_cannot_repeat_previous_setting_writes(monkeypatch, tmp_path):
    lease = collection.TemporaryEventCollection()
    # Failed attempts are single-use too: a retry must take an independent snapshot.
    linked = tmp_path / "existing.jsonl"
    linked.write_text("evidence", encoding="utf-8")
    events = []

    class Engine:
        def __enter__(self):
            events.append("open")
            return SimpleNamespace(read=lambda: 1, read_keywords=lambda: 0)

        def __exit__(self, *args):
            pass

    monkeypatch.setattr(collection, "_EventEngine", Engine)
    with pytest.raises(FileExistsError):
        with lease.enabled(linked):
            pytest.fail("No probe")
    with pytest.raises(collection.EventCollectionError, match="cannot_be_reused"):
        with lease.enabled(tmp_path / "new.jsonl"):
            pytest.fail("No probe")
    assert events == ["open"] and not (tmp_path / "new.jsonl").exists()


def test_guard_must_be_ready_before_first_windows_setting_write(monkeypatch, tmp_path):
    events = []
    engine = SimpleNamespace(
        read=lambda: 0,
        read_keywords=lambda: 0,
        set=lambda value: pytest.fail("No writes without guardian"),
        set_keywords=lambda value: pytest.fail("No keyword writes"),
    )

    class Engine:
        def __enter__(self):
            return engine

        def __exit__(self, *args):
            events.append("engine_close")

    class Guard:
        report = {"ready": False}

        def start(self, snapshot):
            events.append("guard_start")
            assert snapshot["restore_collection"] and not snapshot["restore_keywords"]
            raise collection.RecoveryGuardError("guardian_not_ready")

        def close(self):
            events.append("guard_close")

    monkeypatch.setattr(collection, "_EventEngine", Engine)
    monkeypatch.setattr(collection, "RecoveryGuard", Guard)
    lease = collection.TemporaryEventCollection()
    with pytest.raises(collection.RecoveryGuardError, match="guardian_not_ready"):
        with lease.enabled(tmp_path / "journal.jsonl"):
            pytest.fail("No probe without guardian")
    assert events == ["guard_start", "guard_close", "engine_close"]
    assert not lease.report["change_attempted"] and lease.report["restored_verified"]


def test_guard_cleanup_failure_blocks_success_even_after_local_restore(monkeypatch, tmp_path):
    writes = []
    engine = SimpleNamespace(
        read=lambda: 1 if writes == [1] else 0,
        read_keywords=lambda: 0,
        set=lambda value: writes.append(value),
        set_keywords=lambda value: pytest.fail("No keyword writes"),
    )

    class Engine:
        def __enter__(self):
            return engine

        def __exit__(self, *args):
            pass

    class Guard:
        report = {"ready": True, "restoration_verified": False}

        def start(self, snapshot):
            pass

        def ensure_active(self):
            pass

        def close(self):
            raise collection.RecoveryGuardError("guardian_unconfirmed")

    monkeypatch.setattr(collection, "_EventEngine", Engine)
    monkeypatch.setattr(collection, "RecoveryGuard", Guard)
    lease = collection.TemporaryEventCollection()
    with pytest.raises(collection.EventCollectionError, match="restore_failed"):
        with lease.enabled(tmp_path / "journal.jsonl"):
            pass
    assert writes == [1, 0] and not lease.report["restored_verified"]
