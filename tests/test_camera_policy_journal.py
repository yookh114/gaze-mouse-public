"""Temporary files and crypto doubles only; no WFP/DPAPI/camera native calls."""

import ctypes as c
import hmac
import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

from gaze_mouse import camera_policy_journal as journal
from gaze_mouse.camera_network_policy_design import (
    AuthorizationLayer,
    FilterRecord,
    PackageBlockFilter,
    PolicyLifetime,
)
from gaze_mouse.windows_camera_policy import CameraPolicyError, OwnershipPlan
from gaze_mouse.windows_isolation import AppContainerPolicy
from gaze_mouse.windows_policy_types import Blob

PROFILE = AppContainerPolicy("S-1-15-2-11-22-33-44-55-66-77")


@pytest.fixture(autouse=True)
def prohibit_native_dll(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("Native DLLs are outside these mock tests")

    monkeypatch.setattr(c, "WinDLL", forbidden)


class ProtectedCodecModel:
    """Test-only reversible byte transform with a keyed integrity model, not DPAPI."""

    def __init__(self):
        self.calls = []
        self.failure = False

    def protect(self, data, context):
        self.calls.append((data, context))
        if self.failure:
            raise CameraPolicyError("model_protection_failed")
        body = bytes(value ^ 0xA5 for value in data)
        return hmac.digest(b"test-only-not-a-product-key", context + body, "sha256") + body

    def unprotect(self, data, context):
        if not hmac.compare_digest(
            data[:32], hmac.digest(b"test-only-not-a-product-key", context + data[32:], "sha256")
        ):
            raise CameraPolicyError("model_integrity_failed")
        return bytes(value ^ 0xA5 for value in data[32:])


@pytest.fixture
def owner(tmp_path):
    plan = OwnershipPlan(PROFILE, PolicyLifetime.NONPERSISTENT)
    codec = ProtectedCodecModel()
    log = journal.ProtectedPolicyJournal(tmp_path, codec)
    records = tuple(
        FilterRecord(100 + index, PackageBlockFilter(layer, PROFILE.sid))
        for index, layer in enumerate(AuthorizationLayer)
    )
    return log, plan, records, codec


def test_complete_append_log_is_readable_by_new_owner_but_does_not_resume_it(owner):
    log, plan, records, codec = owner
    log.planned(plan)
    log.before_commit(plan, records)
    log.before_commit(plan, records)
    log.completed(plan)
    log.completed(plan)
    restored = journal.ProtectedPolicyJournal(log._directory, codec)
    assert restored.read(plan) == (
        journal.PolicyJournalRecord(0, journal.JournalPhase.PLANNED, ()),
        journal.PolicyJournalRecord(1, journal.JournalPhase.PRECOMMIT, records),
        journal.PolicyJournalRecord(2, journal.JournalPhase.PRECOMMIT, records),
        journal.PolicyJournalRecord(3, journal.JournalPhase.COMPLETE, records),
    )
    assert restored._plan is None
    with pytest.raises(ValueError, match="plan_mismatch"):
        restored.completed(plan)
    assert len(list(log._directory.iterdir())) == 4
    assert PROFILE.sid not in repr(restored.read(plan))


def test_only_policy_metadata_is_protected_and_no_plaintext_sid_is_written(owner):
    log, plan, records, codec = owner
    log.planned(plan)
    log.before_commit(plan, records)
    for data, context in codec.calls:
        body = json.loads(data)
        assert set(body) == {"version", "plan", "sequence", "previous", "phase", "bindings"}
        assert body["plan"] == journal._plan_body(plan)
        assert context == journal._DOMAIN + plan.session.bytes
    assert all(PROFILE.sid.encode() not in path.read_bytes() for path in log._directory.iterdir())


def test_records_are_fsynced_before_returning_and_never_overwritten(owner, monkeypatch):
    log, plan, _, _ = owner
    calls = []
    original = journal.os.fsync

    def sync(fd):
        calls.append(journal.os.fstat(fd).st_size)
        original(fd)

    monkeypatch.setattr(journal.os, "fsync", sync)
    log.planned(plan)
    first = log._path(plan, 0).read_bytes()
    second = journal.ProtectedPolicyJournal(log._directory, log._codec)
    with pytest.raises(FileExistsError):
        second.planned(plan)
    assert log._path(plan, 0).read_bytes() == first and calls == [len(first)]


def test_flush_failure_preserves_evidence_and_blocks_retry_without_advancing(owner, monkeypatch):
    log, plan, _, _ = owner

    def fail(fd):
        raise OSError("flush_failed")

    monkeypatch.setattr(journal.os, "fsync", fail)
    with pytest.raises(OSError, match="flush_failed"):
        log.planned(plan)
    assert log._sequence == 0 and log._plan is None
    assert log._path(plan, 0).is_file()
    with pytest.raises(FileExistsError):
        log.planned(plan)


def test_crypto_failure_creates_no_file_and_a_clean_retry_is_possible(owner):
    log, plan, _, codec = owner
    codec.failure = True
    with pytest.raises(CameraPolicyError):
        log.planned(plan)
    assert not list(log._directory.iterdir())
    codec.failure = False
    log.planned(plan)
    assert log.read(plan) == (journal.PolicyJournalRecord(0, journal.JournalPhase.PLANNED, ()),)


@pytest.mark.parametrize(
    "operation", ["commit_before_plan", "wrong_plan", "replan", "after_complete"]
)
def test_invalid_lifecycle_never_appends(owner, operation):
    log, plan, records, _ = owner
    if operation != "commit_before_plan":
        log.planned(plan)
        if operation == "after_complete":
            log.completed(plan)
    before = sorted(path.name for path in log._directory.iterdir())
    with pytest.raises(ValueError):
        if operation in {"commit_before_plan", "after_complete"}:
            log.before_commit(plan, records)
        elif operation == "wrong_plan":
            log.completed(
                replace(plan, profile=AppContainerPolicy("S-1-15-2-21-22-33-44-55-66-77"))
            )
        else:
            log.planned(plan)
    assert sorted(path.name for path in log._directory.iterdir()) == before


@pytest.mark.parametrize(
    "kind", ["list", "duplicate_id", "duplicate_layer", "wrong_sid", "shrink", "changed_id"]
)
def test_binding_scope_and_previously_recorded_identity_cannot_change(owner, kind):
    log, plan, records, _ = owner
    log.planned(plan)
    log.before_commit(plan, records)
    bad = {
        "list": list(records),
        "duplicate_id": (records[0], replace(records[1], identifier=100)),
        "duplicate_layer": (records[0], replace(records[0], identifier=999)),
        "wrong_sid": (
            FilterRecord(
                999,
                PackageBlockFilter(AuthorizationLayer.CONNECT_V4, "S-1-15-2-21-22-33-44-55-66-77"),
            ),
        ),
        "shrink": records[:1],
        "changed_id": (replace(records[0], identifier=999), *records[1:]),
    }[kind]
    with pytest.raises(ValueError):
        log.before_commit(plan, bad)
    assert log._sequence == 2


@pytest.mark.parametrize(
    "kind", ["tamper", "gap", "extra_name", "oversize", "empty", "hardlink", "chain"]
)
def test_corrupt_records_are_preserved_and_never_treated_as_cleanup_authority(owner, kind):
    log, plan, records, codec = owner
    log.planned(plan)
    log.before_commit(plan, records)
    first, second = log._path(plan, 0), log._path(plan, 1)
    if kind == "tamper":
        second.write_bytes(b"corrupted")
    elif kind == "gap":
        second.rename(log._path(plan, 2))
    elif kind == "extra_name":
        (log._directory / f"{plan.session.hex}.bad.dpapi").write_bytes(b"untrusted")
    elif kind == "oversize":
        second.write_bytes(b"x" * (journal.MAX_RECORD_BYTES + 1))
    elif kind == "empty":
        second.write_bytes(b"")
    elif kind == "hardlink":
        journal.os.link(first, log._directory / "unrelated-link")
    else:
        body = json.loads(
            codec.unprotect(second.read_bytes(), journal._DOMAIN + plan.session.bytes)
        )
        body["previous"] = "0" * 64
        second.write_bytes(
            codec.protect(json.dumps(body).encode(), journal._DOMAIN + plan.session.bytes)
        )
    before = {path.name: path.read_bytes() for path in log._directory.iterdir()}
    with pytest.raises((ValueError, CameraPolicyError)):
        log.read(plan)
    assert {path.name: path.read_bytes() for path in log._directory.iterdir()} == before


@pytest.mark.parametrize(
    "change",
    ["version_bool", "sequence_bool", "plan", "extra", "phase", "bindings", "id_bool", "layer"],
)
def test_decoded_schema_remains_strict_even_when_codec_accepts_the_blob(owner, change):
    log, plan, _, codec = owner
    log.planned(plan)
    path = log._path(plan, 0)
    body = json.loads(codec.unprotect(path.read_bytes(), journal._DOMAIN + plan.session.bytes))
    if change == "version_bool":
        body["version"] = True
    elif change == "sequence_bool":
        body["sequence"] = False
    elif change == "plan":
        body["plan"]["sublayer"] = str(plan.session)
    elif change == "extra":
        body["camera_image"] = "not allowed"
    elif change == "phase":
        body["phase"] = "complete"
    elif change == "bindings":
        body["bindings"] = [[100, "unexpected", "third field"]]
    elif change == "id_bool":
        body["bindings"] = [[True, AuthorizationLayer.CONNECT_V4.value]]
    else:
        body["bindings"] = [[100, "invalid_layer"]]
    path.write_bytes(codec.protect(json.dumps(body).encode(), journal._DOMAIN + plan.session.bytes))
    with pytest.raises(ValueError):
        log.read(plan)


def test_foreign_session_files_are_not_read_or_changed(owner):
    log, plan, _, _ = owner
    foreign = log._directory / "another-session.dpapi"
    foreign.write_bytes(b"preserve")
    log.planned(plan)
    assert len(log.read(plan)) == 1 and foreign.read_bytes() == b"preserve"


def test_absent_or_relative_directory_is_not_created(tmp_path):
    with pytest.raises(ValueError):
        journal.ProtectedPolicyJournal(journal.Path("relative"), ProtectedCodecModel())
    missing = tmp_path / "not-created"
    with pytest.raises(FileNotFoundError):
        journal.ProtectedPolicyJournal(missing, ProtectedCodecModel())
    assert not missing.exists()


def test_record_limit_preserves_existing_log(owner, monkeypatch):
    log, plan, records, _ = owner
    monkeypatch.setattr(journal, "MAX_RECORDS", 1)
    log.planned(plan)
    with pytest.raises(ValueError, match="record_limit"):
        log.before_commit(plan, records)
    assert log.read(plan) == (journal.PolicyJournalRecord(0, journal.JournalPhase.PLANNED, ()),)


class NativeFunctionModel:
    def __init__(self, function):
        self.function = function

    def __call__(self, *args):
        return self.function(*args)


@pytest.fixture
def dpapi_model():
    state = SimpleNamespace(buffers=[], freed=[], failure=False, invalid=False, corrupt=False)

    def transform(decrypt, source, description, entropy, reserved, prompt, flags, result):
        assert description is reserved is prompt is None and flags == 1
        raw = c.string_at(source._obj.data, source._obj.size)
        assert c.string_at(entropy._obj.data, entropy._obj.size).startswith(journal._DOMAIN)
        data = raw[1:] if decrypt else b"P" + raw
        if state.corrupt and decrypt:
            data = data[:-1] + b"!"
        buffer = (c.c_ubyte * len(data)).from_buffer_copy(data)
        state.buffers.append(buffer)
        result._obj.size, result._obj.data = len(data), c.cast(buffer, c.POINTER(c.c_ubyte))
        if state.invalid:
            result._obj.size = 0
        return not state.failure

    def free(address):
        state.freed.append(address.value)
        return None

    api = SimpleNamespace(
        CryptProtectData=NativeFunctionModel(lambda *args: transform(False, *args)),
        CryptUnprotectData=NativeFunctionModel(lambda *args: transform(True, *args)),
    )
    kernel = SimpleNamespace(LocalFree=NativeFunctionModel(free))
    codec = journal.WindowsJournalCodec(api=api, kernel=kernel)
    return codec, state, api


def test_dpapi_signatures_user_scope_integrity_and_memory_cleanup_use_only_models(dpapi_model):
    codec, state, api = dpapi_model
    context = journal._DOMAIN + b"s" * 16
    encrypted = codec.protect(b"payload", context)
    assert codec.unprotect(encrypted, context) == b"payload"
    assert len(state.freed) == 2
    assert all(not any(buffer) for buffer in state.buffers)
    assert api.CryptProtectData.argtypes[0] == c.POINTER(Blob)
    assert api.CryptUnprotectData.argtypes[1] == c.c_void_p
    state.corrupt = True
    with pytest.raises(CameraPolicyError, match="integrity"):
        codec.unprotect(encrypted, context)
    assert len(state.freed) == 3


@pytest.mark.parametrize("failure", ["native_failure", "invalid_result"])
def test_dpapi_failure_still_releases_allocated_result(dpapi_model, failure):
    codec, state, _ = dpapi_model
    state.failure, state.invalid = failure == "native_failure", failure == "invalid_result"
    with pytest.raises(CameraPolicyError):
        codec.protect(b"payload", journal._DOMAIN + b"s" * 16)
    assert len(state.freed) == 1


def test_dpapi_rejects_oversize_input_and_wrong_session_context_before_native_call(dpapi_model):
    codec, state, _ = dpapi_model
    with pytest.raises(ValueError):
        codec.protect(b"x" * journal.MAX_RECORD_BYTES, journal._DOMAIN + b"s" * 16)
    with pytest.raises(ValueError):
        codec.unprotect(b"blob", b"wrong-context")
    assert not state.buffers


def test_failed_native_free_retains_allocation_for_explicit_retry(dpapi_model):
    codec, state, _ = dpapi_model
    codec._kernel.LocalFree = NativeFunctionModel(lambda address: address.value)
    with pytest.raises(CameraPolicyError, match="free_failed"):
        codec.protect(b"payload", journal._DOMAIN + b"s" * 16)
    assert len(codec._pending_free) == 1
    with pytest.raises(CameraPolicyError, match="cleanup_pending"):
        codec.unprotect(b"anything", journal._DOMAIN + b"s" * 16)
    codec._kernel.LocalFree = NativeFunctionModel(lambda address: None)
    codec.close()
    assert not codec._pending_free and len(state.buffers) == 1
