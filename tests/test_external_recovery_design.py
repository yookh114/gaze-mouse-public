"""Transport-design model only: queues, threads and synthetic settings, not native IPC.

Exercise the existing recovery/collection code with an already-running owner. This
does not establish process/job independence or authenticate a Windows pipe peer.
"""

import io
import json
import queue
import sys
import threading
from types import SimpleNamespace

import pytest

from gaze_mouse import wfp_guard
from gaze_mouse import windows_event_collection as collection

SNAPSHOT = {
    "original_value": 0,
    "original_keywords": 3,
    "restore_collection": True,
    "restore_keywords": True,
}


class Settings:
    def __init__(self, fault=None):
        self.values = {"collection": 0, "keywords": 3}
        self.writes = []
        self.fault = fault

    def engine(self, role):
        settings = self

        class Engine:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def read(self):
                return settings.values["collection"]

            def read_keywords(self):
                if role == "owner" and settings.fault == "snapshot":
                    return 11
                return settings.values["keywords"]

            def set(self, value):
                self.write("collection", value)

            def set_keywords(self, value):
                self.write("keywords", value)

            def write(self, key, value):
                settings.writes.append((role, key, value))
                if role == "owner" and settings.fault == key:
                    raise RuntimeError("synthetic_restore_failed")
                settings.values[key] = value

        return Engine


class Commands:
    def __init__(self):
        self.messages = queue.Queue()
        self.closed = False
        self.eof_read = threading.Event()

    def readline(self, limit):
        line = self.messages.get()
        if not line:
            self.eof_read.set()
        return line[:limit]

    def send(self, line):
        assert not self.closed
        self.messages.put(line)

    def close(self):
        if not self.closed:
            self.closed = True
            self.messages.put("")


class Replies:
    def __init__(self):
        self.messages = queue.Queue()
        self.lines = []

    def write(self, line):
        self.lines.append(line)
        self.messages.put(line)

    def flush(self):
        pass


class OwnerModel:
    """One pre-started, single-session owner; no diagnostic-owned process handle."""

    def __init__(self, settings, *, timeout=1):
        self.commands, self.replies = Commands(), Replies()
        self.code = None

        def run():
            self.code = wfp_guard.serve(
                self.commands, self.replies, settings.engine("owner"), timeout=timeout
            )

        self.thread = threading.Thread(target=run)
        self.thread.start()

    def finish(self):
        self.commands.close()
        self.thread.join(timeout=3)
        assert not self.thread.is_alive()
        assert self.commands.eof_read.wait(timeout=1)


class AttachedClientModel:
    """Test-only facade for the lease's existing start/active/close contract."""

    def __init__(self, owner):
        self.owner = owner
        self.report = {
            "verification_kind": "synthetic_transport_only",
            "independent_lifetime_verified": False,
            "ready": False,
            "restoration_verified": False,
        }
        self.started = False

    def start(self, snapshot):
        if self.started or not self.owner.thread.is_alive():
            raise wfp_guard.RecoveryGuardError("recovery_guard_not_active")
        self.started = True
        self.owner.commands.send(json.dumps(snapshot) + "\n")
        if self.owner.replies.messages.get(timeout=2) != "ready\n":
            raise wfp_guard.RecoveryGuardError("recovery_guard_start_failed")
        self.report["ready"] = True

    def ensure_active(self):
        if not self.report["ready"] or not self.owner.thread.is_alive():
            raise wfp_guard.RecoveryGuardError("recovery_guard_not_active")

    def close(self):
        if not self.started:
            return
        if self.owner.thread.is_alive():
            self.owner.commands.send("release\n")
        self.owner.finish()
        verified = self.owner.code == 0 and self.owner.replies.lines[-1] in (
            "restored\n",
            "verified\n",
        )
        self.report["restoration_verified"] = verified
        if not verified:
            raise wfp_guard.RecoveryGuardError("recovery_guard_restore_unverified")


@pytest.fixture(autouse=True)
def forbid_native_operations(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Design tests must not open native engines or start processes")

    monkeypatch.setattr(collection, "_EventEngine", forbidden)
    monkeypatch.setattr(wfp_guard.c, "WinDLL", forbidden)
    monkeypatch.setattr(wfp_guard.subprocess, "Popen", forbidden)


@pytest.mark.parametrize(
    "ending,code,reply",
    [
        ("release", 0, "restored\n"),
        ("disconnect", 0, "restored\n"),
        ("invalid", 1, "restored\n"),
        ("deadline", 2, "expired\n"),
    ],
)
def test_prestarted_owner_recovers_after_client_end_without_client_teardown(ending, code, reply):
    settings = Settings()
    owner = OwnerModel(settings, timeout=0.2 if ending == "deadline" else 1)
    try:
        owner.commands.send(json.dumps(SNAPSHOT) + "\n")
        assert owner.replies.messages.get(timeout=2) == "ready\n"
        settings.values = {"collection": 1, "keywords": 7}
        if ending == "disconnect":
            owner.commands.close()
        elif ending != "deadline":
            owner.commands.send("release\n" if ending == "release" else "invalid\n")
        assert owner.replies.messages.get(timeout=2) == reply
    finally:
        owner.finish()
    assert (owner.code, settings.values, settings.writes, owner.replies.lines) == (
        code,
        {"collection": 0, "keywords": 3},
        [("owner", "keywords", 3), ("owner", "collection", 0)],
        ["ready\n", reply],
    )


@pytest.mark.parametrize("fault", ["keywords", "collection"])
def test_external_disconnect_attempts_both_restorations_but_never_hides_failure(fault):
    settings = Settings(fault)
    owner = OwnerModel(settings)
    try:
        owner.commands.send(json.dumps(SNAPSHOT) + "\n")
        assert owner.replies.messages.get(timeout=2) == "ready\n"
        settings.values = {"collection": 1, "keywords": 7}
        owner.commands.close()
        assert owner.replies.messages.get(timeout=2) == "failed\n"
    finally:
        owner.finish()
    assert (owner.code, settings.values, settings.writes) == (
        1,
        {
            "collection": 1 if fault == "collection" else 0,
            "keywords": 7 if fault == "keywords" else 3,
        },
        [("owner", "keywords", 3), ("owner", "collection", 0)],
    )


@pytest.mark.parametrize("body_fails", [False, True])
def test_existing_lease_can_use_prestarted_owner_and_preserves_body_failure(
    monkeypatch, tmp_path, body_fails
):
    settings = Settings()
    owner = OwnerModel(settings)
    client = AttachedClientModel(owner)
    monkeypatch.setattr(collection, "_EventEngine", settings.engine("diagnostic"))
    monkeypatch.setattr(collection, "RecoveryGuard", lambda: client)
    lease = collection.TemporaryEventCollection(capability_drops=True)
    journal = tmp_path / "synthetic-journal.jsonl"
    try:

        def run():
            with lease.enabled(journal):
                assert settings.values == {"collection": 1, "keywords": 7}
                assert owner.thread.is_alive()
                if body_fails:
                    raise ValueError("synthetic_body_failure")

        if body_fails:
            with pytest.raises(ValueError, match="synthetic_body_failure"):
                run()
        else:
            run()
    finally:
        owner.finish()
    assert settings.values == {"collection": 0, "keywords": 3}
    assert settings.writes == [
        ("diagnostic", "collection", 1),
        ("diagnostic", "keywords", 7),
        ("diagnostic", "keywords", 3),
        ("diagnostic", "collection", 0),
    ]
    assert client.report == {
        "verification_kind": "synthetic_transport_only",
        "independent_lifetime_verified": False,
        "ready": True,
        "restoration_verified": True,
    }
    records = [json.loads(line) for line in journal.read_text().splitlines()]
    assert [record["state"] for record in records] == ["snapshot", "enabled", "finished"]
    assert lease.report["restored_verified"]


@pytest.mark.parametrize("failure", ["unavailable", "deadline"])
def test_missing_or_expired_external_owner_never_counts_as_a_successful_lease(
    monkeypatch, tmp_path, failure
):
    settings = Settings()
    owner = OwnerModel(settings, timeout=0.2 if failure == "deadline" else 1)
    client = AttachedClientModel(owner)
    if failure == "unavailable":
        owner.finish()
    monkeypatch.setattr(collection, "_EventEngine", settings.engine("diagnostic"))
    monkeypatch.setattr(collection, "RecoveryGuard", lambda: client)
    lease = collection.TemporaryEventCollection(capability_drops=True)
    body_reached = False
    try:
        with pytest.raises((collection.EventCollectionError, wfp_guard.RecoveryGuardError)):
            with lease.enabled(tmp_path / "synthetic-journal.jsonl"):
                body_reached = True
                owner.thread.join(timeout=2)
                assert not owner.thread.is_alive()
    finally:
        owner.finish()
    assert body_reached is (failure == "deadline")
    assert settings.values == {"collection": 0, "keywords": 3}
    if failure == "unavailable":
        assert settings.writes == []
        assert not lease.report["change_attempted"]
        assert not lease.report["keyword_change_attempted"]
    else:
        assert not client.report["restoration_verified"]
        assert not lease.report["restored_verified"]


def test_external_owner_snapshot_mismatch_prevents_all_diagnostic_changes(monkeypatch, tmp_path):
    settings = Settings("snapshot")
    owner = OwnerModel(settings)
    client = AttachedClientModel(owner)
    monkeypatch.setattr(collection, "_EventEngine", settings.engine("diagnostic"))
    monkeypatch.setattr(collection, "RecoveryGuard", lambda: client)
    lease = collection.TemporaryEventCollection(capability_drops=True)
    try:
        with pytest.raises(collection.EventCollectionError, match="restore_failed"):
            with lease.enabled(tmp_path / "synthetic-journal.jsonl"):
                pytest.fail("A rejected snapshot must not reach the diagnostic body")
    finally:
        owner.finish()
    assert (owner.code, settings.values, settings.writes, owner.replies.lines) == (
        1,
        {"collection": 0, "keywords": 3},
        [],
        ["failed\n"],
    )
    assert client.report == {
        "verification_kind": "synthetic_transport_only",
        "independent_lifetime_verified": False,
        "ready": False,
        "restoration_verified": False,
    }
    assert not lease.report["change_attempted"]
    assert not lease.report["keyword_change_attempted"]


@pytest.mark.parametrize("membership", [False, True, "query_failed"])
def test_separate_launch_design_still_requires_existing_job_gate_before_engine(
    monkeypatch, capsys, membership
):
    calls = []

    class Function:
        def __init__(self, name):
            self.name = name

        def __call__(self, *args):
            calls.append(self.name)
            if self.name == "GetCurrentProcess":
                return 7
            assert args[:2] == (7, None)
            args[2]._obj.value = membership is True
            return membership != "query_failed"

    api = SimpleNamespace(
        GetCurrentProcess=Function("GetCurrentProcess"),
        IsProcessInJob=Function("IsProcessInJob"),
    )
    monkeypatch.setattr(wfp_guard.c, "WinDLL", lambda *args, **kwargs: api)
    monkeypatch.setattr(sys, "argv", ["wfp_guard.py"])
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(SNAPSHOT) + "\nrelease\n"))
    settings = Settings()
    opened = []

    def engine():
        opened.append("synthetic_engine")
        return settings.engine("owner")()

    monkeypatch.setattr(collection, "_EventEngine", engine)
    code = wfp_guard.main()
    assert (code, capsys.readouterr().out, opened, calls) == (
        0 if membership is False else 1,
        "ready\nverified\n"
        if membership is False
        else "job_bound\n"
        if membership is True
        else "job_query_failed\n",
        ["synthetic_engine"] if membership is False else [],
        ["GetCurrentProcess", "IsProcessInJob"],
    )
    assert settings.writes == []
