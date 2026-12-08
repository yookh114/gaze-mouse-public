"""Local isolation cleanup progress, never authority to delete profiles or change ACLs."""

import json
import os
import re
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .windows_residue import WindowsResidueInspector


class CleanupPhase(StrEnum):
    PREPARED = "prepared"
    PROFILE_CREATING = "profile_creating"
    PROFILE_CREATED = "profile_created"
    ACL_GRANTING = "acl_granting"
    ACTIVE = "active"
    ACL_REMOVED = "acl_removed"
    COMPLETE = "complete"


PROFILE_PATTERN = re.compile(r"GazeMouse\.Probe\.[0-9a-f]{32}")
SID_PATTERN = re.compile(r"S-1-15-2(?:-[0-9]{1,10}){1,15}")
STATE_FILE = "cleanup-state.json"
MAX_STATE_BYTES = 4096


class CleanupJournal:
    def __init__(self, directory: Path, profile_name: str):
        if not PROFILE_PATTERN.fullmatch(profile_name):
            raise ValueError("invalid_probe_profile_name")
        self.directory = directory
        self.profile_name = profile_name
        self.sid = None
        self.mark(CleanupPhase.PREPARED)

    def mark(self, phase: CleanupPhase, *, sid: str | None = None) -> None:
        if not isinstance(phase, CleanupPhase):
            raise ValueError("invalid_cleanup_phase")
        if sid is not None:
            if not SID_PATTERN.fullmatch(sid):
                raise ValueError("invalid_probe_sid")
            self.sid = sid
        if phase not in {CleanupPhase.PREPARED, CleanupPhase.PROFILE_CREATING} and self.sid is None:
            raise ValueError("missing_probe_sid")
        body = {"v": 1, "profile_name": self.profile_name, "sid": self.sid, "phase": phase.value}
        # Flush before system changes; a crash leaves the last committed phase or a temp file.
        temporary = self.directory / (STATE_FILE + ".tmp")
        with temporary.open("x", encoding="utf-8") as stream:
            json.dump(body, stream)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, self.directory / STATE_FILE)


def read_state(path: Path) -> dict:
    if path.is_symlink() or path.is_junction():
        raise ValueError("linked_cleanup_state")
    with path.open("rb") as stream:
        raw = stream.read(MAX_STATE_BYTES + 1)
    if len(raw) > MAX_STATE_BYTES:
        raise ValueError("oversize_cleanup_state")
    value = json.loads(raw)
    if not isinstance(value, dict) or set(value) != {"v", "profile_name", "sid", "phase"}:
        raise ValueError("invalid_cleanup_schema")
    if type(value["v"]) is not int or value["v"] != 1:
        raise ValueError("invalid_cleanup_version")
    if not isinstance(value["profile_name"], str) or not PROFILE_PATTERN.fullmatch(
        value["profile_name"]
    ):
        raise ValueError("invalid_probe_profile_name")
    sid = value["sid"]
    if sid is not None and (not isinstance(sid, str) or not SID_PATTERN.fullmatch(sid)):
        raise ValueError("invalid_probe_sid")
    phase = CleanupPhase(value["phase"])
    if phase not in {CleanupPhase.PREPARED, CleanupPhase.PROFILE_CREATING} and sid is None:
        raise ValueError("missing_probe_sid")
    return value


def audit_trials(work: Path, *, inspector: WindowsResidueInspector | None = None) -> list[dict]:
    """Inspect immediate owned-format directories only; never infer OS cleanup from a file."""
    results = []
    if not work.is_dir():
        return results
    for directory in sorted(work.iterdir()):
        if not directory.name.startswith("isolation-probe-") or not directory.is_dir():
            continue
        if directory.is_symlink() or directory.is_junction():
            results.append({"trial": directory.name, "status": "review", "reason": "linked_trial"})
            continue
        state = directory / STATE_FILE
        result = {"trial": directory.name, "status": "review", "reason": "missing_journal"}
        identity = None
        try:
            body = read_state(state)
        except FileNotFoundError:
            # Older trials predate journals: accept only explicit aggregate cleanup claims.
            report = directory / "report.json"
            try:
                if report.is_symlink() or report.is_junction():
                    raise ValueError("linked_legacy_report")
                with report.open("rb") as stream:
                    raw = stream.read(MAX_STATE_BYTES + 1)
                if len(raw) > MAX_STATE_BYTES:
                    raise ValueError("oversize_legacy_report")
                legacy = json.loads(raw)
                if not isinstance(legacy, dict):
                    raise ValueError("invalid_legacy_report")
                name = legacy.get("profile_name")
                if isinstance(name, str) and PROFILE_PATTERN.fullmatch(name):
                    identity = name, None
                if all(
                    legacy.get(key) is True
                    for key in ("profile_created", "profile_removed", "test_acl_removed")
                ):
                    result.update(status="reported_clean", reason="legacy_report_complete")
            except FileNotFoundError:
                pass
            except OSError:
                result["reason"] = "unreadable_legacy_report"
            except ValueError, TypeError, UnicodeError:
                result["reason"] = "invalid_legacy_report"
        except OSError:
            result["reason"] = "unreadable_journal"
        except ValueError, TypeError, UnicodeError:
            result["reason"] = "invalid_journal"
        else:
            identity = body["profile_name"], body["sid"]
            result["phase"] = body["phase"]
            if body["phase"] == CleanupPhase.COMPLETE:
                result.update(status="reported_clean", reason="journal_complete")
            else:
                result["reason"] = "interrupted_or_pending"
        if (directory / (STATE_FILE + ".tmp")).exists():
            result.update(status="review", reason="uncommitted_state")
        if inspector is not None:
            result["os_observation"] = (
                inspector.inspect(directory, *identity)
                if identity is not None
                else {"status": "not_checked", "reason": "metadata_unavailable"}
            )
        results.append(result)
    return results
