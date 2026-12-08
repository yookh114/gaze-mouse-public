import json

import pytest

from gaze_mouse.isolation_state import (
    MAX_STATE_BYTES,
    STATE_FILE,
    CleanupJournal,
    CleanupPhase,
    audit_trials,
    read_state,
)

PROFILE = "GazeMouse.Probe." + "a" * 32
SID = "S-1-15-2-123-456-789"


def test_journal_roundtrip_and_audit_do_not_claim_os_cleanup(tmp_path):
    directory = tmp_path / "isolation-probe-own"
    directory.mkdir()
    journal = CleanupJournal(directory, PROFILE)
    journal.mark(CleanupPhase.PROFILE_CREATING)
    assert audit_trials(tmp_path) == [
        {
            "trial": directory.name,
            "status": "review",
            "reason": "interrupted_or_pending",
            "phase": "profile_creating",
        }
    ]
    journal.mark(CleanupPhase.PROFILE_CREATED, sid=SID)
    journal.mark(CleanupPhase.ACL_GRANTING)
    journal.mark(CleanupPhase.ACTIVE)
    journal.mark(CleanupPhase.ACL_REMOVED)
    journal.mark(CleanupPhase.COMPLETE)
    assert read_state(directory / STATE_FILE) == {
        "v": 1,
        "profile_name": PROFILE,
        "sid": SID,
        "phase": "complete",
    }
    assert audit_trials(tmp_path) == [
        {
            "trial": directory.name,
            "status": "reported_clean",
            "reason": "journal_complete",
            "phase": "complete",
        }
    ]
    assert list(directory.iterdir()) == [directory / STATE_FILE]


def test_failed_atomic_commit_keeps_last_phase_and_requests_review(tmp_path, monkeypatch):
    directory = tmp_path / "isolation-probe-own"
    directory.mkdir()
    journal = CleanupJournal(directory, PROFILE)
    monkeypatch.setattr(
        "gaze_mouse.isolation_state.os.replace",
        lambda *args: (_ for _ in ()).throw(OSError("test commit failure")),
    )
    with pytest.raises(OSError):
        journal.mark(CleanupPhase.PROFILE_CREATING)
    assert read_state(directory / STATE_FILE)["phase"] == "prepared"
    assert audit_trials(tmp_path)[0]["reason"] == "uncommitted_state"
    assert (directory / (STATE_FILE + ".tmp")).exists()


@pytest.mark.parametrize("damage", ["profile", "sid", "version", "extra", "phase", "missing_sid"])
def test_untrusted_metadata_is_rejected_without_echoing_its_contents(tmp_path, damage):
    directory = tmp_path / "isolation-probe-own"
    directory.mkdir()
    journal = CleanupJournal(directory, PROFILE)
    journal.mark(CleanupPhase.COMPLETE, sid=SID)
    path = directory / STATE_FILE
    body = read_state(path)
    key, value = {
        "profile": ("profile_name", "other-app-profile"),
        "sid": ("sid", "arbitrary-user-sid"),
        "version": ("v", True),
        "extra": ("secret", "private data must not echo"),
        "phase": ("phase", "invalid"),
        "missing_sid": ("sid", None),
    }[damage]
    body[key] = value
    path.write_text(json.dumps(body), encoding="utf-8")
    assert audit_trials(tmp_path) == [
        {"trial": directory.name, "status": "review", "reason": "invalid_journal"}
    ]


def test_oversize_and_incomplete_trials_are_preserved(tmp_path):
    directory = tmp_path / "isolation-probe-own"
    directory.mkdir()
    assert audit_trials(tmp_path)[0]["reason"] == "missing_journal"
    path = directory / STATE_FILE
    raw = b"x" * (MAX_STATE_BYTES + 1)
    path.write_bytes(raw)
    assert audit_trials(tmp_path)[0]["reason"] == "invalid_journal"
    assert path.read_bytes() == raw


@pytest.mark.parametrize("clean", [True, False, 1, "true"])
def test_legacy_report_requires_true_boolean_cleanup_claims(tmp_path, clean):
    directory = tmp_path / "isolation-probe-old"
    directory.mkdir()
    path = directory / "report.json"
    body = {"profile_created": True, "profile_removed": clean, "test_acl_removed": True}
    path.write_text(json.dumps(body), encoding="utf-8")
    assert audit_trials(tmp_path)[0]["status"] == ("reported_clean" if clean is True else "review")
    assert json.loads(path.read_text(encoding="utf-8")) == body


def test_unrelated_directories_and_nested_trials_are_not_inspected(tmp_path):
    unrelated = tmp_path / "other-project"
    nested = unrelated / "isolation-probe-nested"
    nested.mkdir(parents=True)
    (nested / STATE_FILE).write_text("not a journal", encoding="utf-8")
    assert audit_trials(tmp_path) == []


def test_missing_sid_cannot_be_recorded_as_complete(tmp_path):
    journal = CleanupJournal(tmp_path, PROFILE)
    with pytest.raises(ValueError, match="missing_probe_sid"):
        journal.mark(CleanupPhase.COMPLETE)
    assert read_state(tmp_path / STATE_FILE)["phase"] == "prepared"


def test_unreadable_report_is_unknown_not_malformed_or_clean(tmp_path, monkeypatch):
    from pathlib import Path

    directory = tmp_path / "isolation-probe-old"
    directory.mkdir()
    original_open = Path.open

    def denied(path, *args, **kwargs):
        if path.name == "report.json":
            raise PermissionError("private path must not echo")
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", denied)
    assert audit_trials(tmp_path) == [
        {"trial": directory.name, "status": "review", "reason": "unreadable_legacy_report"}
    ]


def test_os_checks_receive_only_validated_trial_identity(tmp_path):
    from types import SimpleNamespace

    directory = tmp_path / "isolation-probe-own"
    directory.mkdir()
    journal = CleanupJournal(directory, PROFILE)
    journal.mark(CleanupPhase.COMPLETE, sid=SID)
    calls = []

    def inspect(path, name, sid):
        calls.append((path, name, sid))
        return {"status": "residue_observed"}

    result = audit_trials(tmp_path, inspector=SimpleNamespace(inspect=inspect))
    assert calls == [(directory, PROFILE, SID)]
    assert result[0]["status"] == "reported_clean"
    assert result[0]["os_observation"] == {"status": "residue_observed"}
    (directory / STATE_FILE).write_text('{"profile_name": "other-app"}', encoding="utf-8")
    result = audit_trials(tmp_path, inspector=SimpleNamespace(inspect=inspect))
    assert len(calls) == 1
    assert result[0]["os_observation"] == {
        "status": "not_checked",
        "reason": "metadata_unavailable",
    }
