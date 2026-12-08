import json
from ctypes import addressof, wintypes
from uuid import uuid4

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from gaze_mouse import benchmark_ui
from gaze_mouse.benchmark import (
    NATIVE_PIXEL_MEASUREMENT,
    BenchmarkSource,
    ClickRunTags,
    TargetingMethod,
    TargetTest,
)
from gaze_mouse.benchmark_ui import TargetTestWindow
from gaze_mouse.core import ClickPath
from gaze_mouse.widgets import apply_theme


@pytest.fixture
def target_window(tmp_path):
    app = QApplication.instance() or QApplication([])
    apply_theme(app)
    clock = [100.0]
    test = TargetTest(TargetingMethod.DIRECT, BenchmarkSource.MANUAL, repeats=1)
    widget = TargetTestWindow(test, tmp_path / "result.json", clock=lambda: clock[0])
    widget.show()
    app.processEvents()
    yield widget, clock
    widget.close()
    app.processEvents()


def test_window_starts_without_trial_or_runtime(target_window):
    widget, _ = target_window
    assert widget.test.trials == []
    assert not widget.running
    assert not widget.report_path.exists()
    assert all(
        button.accessibleName() == f"표적 {i + 1}" and not button.isEnabled()
        for i, button in enumerate(widget.targets)
    )
    assert widget.cluster.geometry().center() == widget.canvas.rect().center()


@pytest.mark.parametrize("width", [396, 397, 398])
@pytest.mark.parametrize("height", [209, 210, 211])
def test_target_cluster_stays_centered_for_odd_and_even_canvas_sizes(target_window, width, height):
    widget, _ = target_window
    widget.canvas.setFixedSize(width, height)
    QApplication.processEvents()
    assert widget.cluster.geometry().center() == widget.canvas.rect().center()
    assert widget.test.trials == [] and not widget.running and not widget.report_path.exists()


def test_pointer_selection_is_recorded_once_not_as_keyboard(target_window):
    widget, clock = target_window
    QTest.mouseClick(widget.start_button, Qt.MouseButton.LeftButton)
    assert widget.running
    clock[0] += 0.3
    QTest.mouseClick(widget.targets[widget.test.target], Qt.MouseButton.LeftButton)
    QApplication.instance().processEvents()
    assert widget.test.trials == [
        {"trial": 1, "outcome": "correct", "elapsed_ms": 300.0, "input_kind": "pointer"}
    ]
    assert not widget.running
    assert not widget.test.aborted


def test_background_selection_is_a_miss_and_escape_saves_partial_result(target_window):
    widget, clock = target_window
    widget.start_test()
    clock[0] += 0.5
    QTest.mouseClick(widget.canvas, Qt.MouseButton.LeftButton, pos=QPoint(2, 2))
    assert widget.test.trials[0]["outcome"] == "miss"
    QTest.keyClick(widget, Qt.Key.Key_Escape)
    saved = json.loads(widget.report_path.read_text(encoding="utf-8"))
    assert saved["aborted"] and not saved["complete"]
    assert saved["misses"] == 1
    assert saved["completed_trials"] == 1


def test_release_delivered_to_press_target_outside_it_counts_as_miss(target_window):
    widget, clock = target_window
    widget.start_test()
    target = widget.targets[widget.test.target]
    QTest.mousePress(target, Qt.MouseButton.LeftButton)
    clock[0] += 0.5
    background = target.mapFromGlobal(widget.canvas.mapToGlobal(QPoint(2, 2)))
    QTest.mouseRelease(target, Qt.MouseButton.LeftButton, pos=background)
    assert widget.test.trials == [
        {"trial": 1, "outcome": "miss", "elapsed_ms": 500.0, "input_kind": "pointer"}
    ]


def test_target_attributes_only_the_matching_native_release(monkeypatch, tmp_path):
    qt = QApplication.instance() or QApplication([])
    tags = ClickRunTags(uuid4())
    test = TargetTest(TargetingMethod.SEMANTIC, BenchmarkSource.GAZE_DECLARED, click_tags=tags)
    clock = [10.0]
    window = TargetTestWindow(test, tmp_path / "tagged.json", clock=lambda: clock[0])
    try:
        window.show()
        qt.processEvents()
        window.start_test()
        target = window.targets[test.target]
        point = target.mapTo(window, target.rect().center())
        dpr = window.devicePixelRatioF()
        native = wintypes.MSG(
            hWnd=int(window.winId()),
            message=0x0202,
            lParam=round(point.x() * dpr) | (round(point.y() * dpr) << 16),
        )
        foreign = ClickRunTags(uuid4()).tag(ClickPath.JEV)
        monkeypatch.setattr(window, "message_extra_info", lambda: foreign)
        clock[0] += 0.6
        assert window.nativeEvent(b"windows_generic_MSG", addressof(native)) == (False, 0)
        assert test.trials == []
        monkeypatch.setattr(window, "message_extra_info", lambda: tags.tag(ClickPath.JEV))
        assert window.nativeEvent(b"windows_generic_MSG", addressof(native)) == (False, 0)
        assert test.trials == [
            {
                "trial": 1,
                "outcome": "correct",
                "elapsed_ms": 600.0,
                "input_kind": "pointer",
                "received_click_path": "jev",
            }
        ]
        QTest.mouseRelease(target, Qt.MouseButton.LeftButton)
        assert len(test.trials) == 1
    finally:
        window.close()
        qt.processEvents()


def test_timeout_and_keyboard_are_not_success_only_measurements(target_window):
    widget, clock = target_window
    widget.start_test()
    clock[0] += 10
    widget.tick()
    assert widget.test.trials[0]["outcome"] == "timeout"
    widget.next_trial()
    clock[0] += 0.4
    widget.targets[widget.test.target].click()
    assert widget.test.report()["keyboard_trials"] == 1


def test_moving_window_aborts_and_preserves_layout_change_evidence(target_window):
    widget, _ = target_window
    widget.start_test()
    widget.move(widget.x() + 10, widget.y())
    QApplication.instance().processEvents()
    assert widget.saved
    assert widget.test.report()["layout_changed"]
    assert not widget.test.complete
    assert not widget.running


def test_native_trial_requires_matching_client_pixels_and_stops_on_dpi_change(
    target_window, monkeypatch
):
    widget, _ = target_window
    widget.native_pixels = True
    wrong_width = widget.width() + 1
    monkeypatch.setattr(
        benchmark_ui, "native_client_geometry", lambda hwnd: (wrong_width, widget.height(), 144)
    )
    widget.start_test()
    assert widget.test.layout is None and not widget.begun and not widget.running
    assert "물리 픽셀" in widget.status.text()

    monkeypatch.setattr(
        benchmark_ui, "native_client_geometry", lambda hwnd: (widget.width(), widget.height(), 144)
    )
    widget.start_test()
    layout = widget.test.layout
    assert layout["measurement"] == NATIVE_PIXEL_MEASUREMENT
    assert layout["windows_dpi"] == 144 and layout["size_44px_exact"]
    dpi_changed = wintypes.MSG(hWnd=int(widget.winId()), message=0x02E0)
    widget.nativeEvent(b"windows_generic_MSG", addressof(dpi_changed))
    assert widget.saved and widget.test.layout_changed and widget.test.aborted


def test_occupied_report_during_test_is_preserved_and_recovery_uses_new_file(target_window):
    widget, _ = target_window
    widget.start_test()
    original = widget.report_path
    original.write_bytes(b"external evidence")
    assert not widget.close()
    assert original.read_bytes() == b"external evidence"
    assert widget.start_button.isEnabled()
    widget.start_button.click()
    assert widget.saved
    assert widget.report_path != original
    assert original.read_bytes() == b"external evidence"
    assert json.loads(widget.report_path.read_text())["aborted"]


def test_complete_report_requires_all_trials_and_is_written_once(target_window):
    widget, clock = target_window
    widget.start_test()
    for index in range(9):
        if index:
            widget.next_trial()
        clock[0] += 0.2
        widget.select(widget.test.target)
    assert widget.saved and widget.test.complete
    saved = widget.report_path.read_bytes()
    assert widget.write_result()
    widget.close()
    assert widget.report_path.read_bytes() == saved


def test_trial_feedback_keeps_targets_stable_and_rendered(target_window, tmp_path):
    widget, clock = target_window
    widget.start_test()
    QApplication.instance().processEvents()
    before = [button.mapToGlobal(button.rect().topLeft()) for button in widget.targets]
    clock[0] += 0.3
    widget.select(widget.test.target)
    QApplication.instance().processEvents()
    assert before == [button.mapToGlobal(button.rect().topLeft()) for button in widget.targets]
    assert not widget.test.aborted
    assert widget.canvas.rect().contains(widget.cluster.geometry())
    assert widget.progress.geometry().bottom() < widget.canvas.geometry().top()
    assert widget.canvas.geometry().bottom() < widget.status.geometry().top()
    assert widget.grab().save(str(tmp_path / "target-feedback.png"))
