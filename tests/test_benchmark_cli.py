import json
import os
import subprocess
import sys
from uuid import uuid4

import pytest

from gaze_mouse import app, benchmark_ui
from gaze_mouse.benchmark import CLICK_ATTRIBUTION


def test_target_window_cli_never_initializes_camera_key_store_or_mouse(monkeypatch, tmp_path):
    report = tmp_path / "result.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "gaze-mouse",
            "--target-test",
            "--smoke-test",
            "--targeting",
            "direct",
            "--test-source",
            "manual",
            "--report",
            str(report),
        ],
    )
    monkeypatch.setattr(app, "enable_dpi_awareness", lambda: None)
    monkeypatch.setattr(app, "MainWindow", lambda **kwargs: pytest.fail("No regular controller"))
    monkeypatch.setattr(app, "CredentialStore", lambda: pytest.fail("No key access"))
    seen = []
    monkeypatch.setattr(
        benchmark_ui,
        "run_test",
        lambda test, path, **kwargs: seen.append((test.report(), path, kwargs)),
    )
    app.main()
    assert len(seen) == 1
    assert seen[0][0]["method_declared"] == "direct"
    assert seen[0][0]["input_source_declared"] == "manual"
    assert seen[0][1:] == (report.absolute(), {"smoke": True})
    assert not report.exists()


@pytest.mark.parametrize(
    "flags",
    [
        ["--target-test"],
        ["--test-seed", "1"],
        ["--target-test", "--self-test"],
        ["--target-test", "--worker-guard-test"],
        ["--target-test", "--camera-session-test"],
    ],
)
def test_invalid_test_combination_fails_before_native_changes(monkeypatch, flags):
    monkeypatch.setattr(sys, "argv", ["gaze-mouse", *flags])
    monkeypatch.setattr(app, "enable_dpi_awareness", lambda: pytest.fail("No native work"))
    with pytest.raises(SystemExit) as error:
        app.main()
    assert error.value.code == 2


def test_target_cli_rejects_occupied_result_before_opening_window(monkeypatch, tmp_path):
    report = tmp_path / "saved.json"
    report.write_bytes(b"original evidence")
    monkeypatch.setattr(sys, "argv", ["gaze-mouse", "--target-test", "--report", str(report)])
    monkeypatch.setattr(app, "enable_dpi_awareness", lambda: None)
    monkeypatch.setattr(benchmark_ui, "run_test", lambda *args, **kwargs: pytest.fail("No window"))
    with pytest.raises(SystemExit) as error:
        app.main()
    assert error.value.code == 2
    assert report.read_bytes() == b"original evidence"


def test_cli_shares_run_tag_only_with_opted_in_gaze_target_test(monkeypatch, tmp_path):
    report = tmp_path / "marked.json"
    run_id = uuid4().hex
    args = ["gaze-mouse", "--target-test", "--report", str(report), "--click-run-id", run_id]
    monkeypatch.setattr(sys, "argv", args)
    with pytest.raises(SystemExit) as error:
        app.main()
    assert error.value.code == 2
    args.extend(["--test-source", "gaze-declared"])
    seen = []
    monkeypatch.setattr(app, "enable_dpi_awareness", lambda: None)
    monkeypatch.setattr(
        benchmark_ui, "run_test", lambda test, path, **kw: seen.append(test.report())
    )
    app.main()
    assert seen[0]["click_attribution"] == CLICK_ATTRIBUTION
    assert run_id not in str(seen[0])


@pytest.mark.parametrize("scale", ["1.25", "1.5", "1.75"])
def test_target_entry_starts_in_unit_pixel_space_even_with_inherited_fractional_scale(
    tmp_path, scale
):
    report = tmp_path / "layout.json"
    code = """
import sys
from pathlib import Path
from gaze_mouse import benchmark_ui as ui
from gaze_mouse.benchmark import BenchmarkSource, TargetingMethod, TargetTest
from PySide6.QtCore import QTimer

class InspectLayout(ui.TargetTestWindow):
    def show(self):
        super().show()
        self.start_test()
        QTimer.singleShot(0, self.close)

ui.TargetTestWindow = InspectLayout
ui.run_test(TargetTest(TargetingMethod.DIRECT, BenchmarkSource.MANUAL), Path(sys.argv[1]))
"""
    env = dict(
        os.environ,
        QT_QPA_PLATFORM="offscreen",
        QT_ENABLE_HIGHDPI_SCALING="1",
        QT_SCALE_FACTOR=scale,
        QT_SCREEN_SCALE_FACTORS=scale,
    )
    subprocess.run(
        [sys.executable, "-B", "-c", code, str(report)],
        env=env,
        check=True,
        capture_output=True,
        timeout=15,
    )
    layout = json.loads(report.read_text(encoding="utf-8"))["layout"]
    assert layout["device_pixel_ratio"] == 1
    assert layout["observed_sizes_px"] == [[44, 44]] * 9
