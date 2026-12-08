import json
import os
import subprocess
import sys

import pytest

from gaze_mouse import app


@pytest.mark.parametrize(
    "flags",
    [
        ["--performance-seconds", "1"],
        ["--performance-report", "unused.json", "--target-test", "--report", "other.json"],
        ["--performance-report", "unused.json", "--self-test"],
        ["--performance-report", "unused.json", "--worker-guard-test"],
        ["--performance-report", "unused.json", "--report", "other.json"],
        ["--performance-report", "unused.json", "--performance-seconds", "0"],
        ["--performance-report", "unused.json", "--performance-seconds", "nan"],
    ],
)
def test_bad_measurement_flags_fail_before_native_or_file_changes(monkeypatch, flags):
    monkeypatch.setattr(sys, "argv", ["gaze-mouse", *flags])
    monkeypatch.setattr(app, "enable_dpi_awareness", lambda: pytest.fail("No native work"))
    with pytest.raises(SystemExit) as error:
        app.main()
    assert error.value.code == 2


def test_occupied_measurement_report_is_preserved(monkeypatch, tmp_path):
    path = tmp_path / "existing.json"
    path.write_bytes(b"original evidence")
    monkeypatch.setattr(sys, "argv", ["gaze-mouse", "--performance-report", str(path)])
    monkeypatch.setattr(app, "enable_dpi_awareness", lambda: pytest.fail("No native work"))
    with pytest.raises(SystemExit) as error:
        app.main()
    assert error.value.code == 2
    assert path.read_bytes() == b"original evidence"


def test_smoke_with_opt_in_recording_exports_only_an_empty_preview(tmp_path):
    path = tmp_path / "empty.json"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "gaze_mouse",
            "--smoke-test",
            "--performance-report",
            str(path),
            "--data-dir",
            str(tmp_path / "profile"),
        ],
        env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
        capture_output=True,
        timeout=12,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    assert result.returncode == 0
    report = json.loads(path.read_text())
    assert report["check_kind"] == "local-pipeline-performance"
    assert report["input_backend"] == "preview-recording"
    assert not report["started"] and not report["window_complete"]
    assert not report["release_acceptance_verified"] and not report["network_privacy_verified"]
    assert report["received_observations"] == report["gui_observations"] == 0
    assert report["movement_submissions"] == {"direct": 0, "snap": 0, "magnified": 0, "frozen": 0}
