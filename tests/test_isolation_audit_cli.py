import importlib.util
import json
from pathlib import Path

import pytest


@pytest.mark.parametrize("save", [False, True])
def test_cli_saves_only_new_aggregate_report_when_requested(tmp_path, monkeypatch, capsys, save):
    spec = importlib.util.spec_from_file_location(
        "audit_cli", Path(__file__).resolve().parents[1] / "scripts/audit_isolation.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "__file__", str(tmp_path / "scripts/audit_isolation.py"))
    monkeypatch.setattr(module.os.sys, "argv", ["audit", "--save-report"] if save else ["audit"])
    assert module.main() == 0
    report = json.loads(capsys.readouterr().out)
    assert report["read_only"] is True and report["os_cleanup_verified"] is False
    assert report["trials"] == []
    if save:
        path = Path(report.pop("report_file"))
        assert path.parent == tmp_path / "work"
        assert json.loads(path.read_text(encoding="utf-8")) == report
        assert list(path.parent.iterdir()) == [path]
    else:
        assert not (tmp_path / "work").exists()


@pytest.mark.parametrize(
    ("statuses", "expected"),
    [
        ([], 1),
        (["no_residue_observed"], 0),
        (["residue_observed"], 1),
        (["unknown"], 1),
        (["not_checked"], 1),
        ([None], 1),
        (["no_residue_observed", "not_checked"], 1),
    ],
)
def test_os_check_exit_status_preserves_incomplete_results(
    tmp_path, monkeypatch, capsys, statuses, expected
):
    from gaze_mouse import windows_residue

    spec = importlib.util.spec_from_file_location(
        "audit_cli", Path(__file__).resolve().parents[1] / "scripts/audit_isolation.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "__file__", str(tmp_path / "scripts/audit_isolation.py"))
    monkeypatch.setattr(module.os.sys, "argv", ["audit", "--os-check"])
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(windows_residue, "WindowsResidueInspector", lambda path: object())
    trials = [
        {"status": "reported_clean", "os_observation": {"status": status}}
        if status is not None
        else {"status": "review", "reason": "linked_trial"}
        for status in statuses
    ]
    monkeypatch.setattr(module, "audit_trials", lambda work, inspector: trials)
    assert module.main() == expected
    report = json.loads(capsys.readouterr().out)
    assert report["exit_code"] == expected
    assert report["trials"] == trials
    assert report["os_check_requested"] is True
    assert report["os_cleanup_verified"] is False
    assert report["summary"]["trial_count"] == len(trials)
