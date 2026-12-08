import time
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QAbstractAnimation, Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton, QStyle, QStyleOptionButton

from gaze_mouse.core import ControlMode, FrameObservation
from gaze_mouse.widgets import SettingsDialog


@pytest.mark.parametrize("width", [380, 900])
def test_display_restart_notice_is_readable_without_blocking_settings(
    window, tmp_path, monkeypatch, width
):
    opened = []

    def reject_settings(dialog):
        opened.append(dialog)
        return dialog.DialogCode.Rejected

    monkeypatch.setattr(SettingsDialog, "exec", reject_settings)
    registered_fonts = [
        QFontDatabase.addApplicationFont(path)
        for path in ("C:/Windows/Fonts/malgun.ttf", "C:/Windows/Fonts/segoeui.ttf")
    ]
    try:
        window.timer.stop()
        window.resize(width, 650)
        QApplication.processEvents()
        window.latest = FrameObservation(time.monotonic(), 1, (0.1,) * 8)
        window.begin_calibration()
        window.display_changed()
        window.pause()
        window.activateWindow()
        QApplication.processEvents()
        assert window.summary.text() == window.summary.accessibleDescription() == window.message
        assert "다시 시작" in window.summary.text() and "18점 보정" in window.summary.text()
        assert window.summary.height() >= window.summary.heightForWidth(window.summary.width())
        assert window.state_badge.text() == "재시작 필요"
        settings_action = window.settings_nav if width >= 720 else window.settings_button
        for button in (window.control_button, settings_action, window.zoom_button):
            assert button.isVisible()
            assert window.rect().contains(button.mapTo(window, button.rect().topLeft()))
            assert window.rect().contains(button.mapTo(window, button.rect().bottomRight()))
        assert window.isVisible() and not window.overlay.isVisible()
        assert settings_action.isEnabled()
        settings_action.setFocus()
        QTest.keyClick(settings_action, Qt.Key.Key_Space)
        assert len(opened) == 1 and not window.settings_open and not window.input.active
        assert window.grab().save(str(tmp_path / f"display-restart-{width}.png"))
        assert window.input.backend.events == []
    finally:
        for font_id in registered_fonts:
            if font_id >= 0:
                QFontDatabase.removeApplicationFont(font_id)


def test_primary_button_describes_calibration_and_cancel(window):
    window.latest = FrameObservation(time.monotonic(), 1, (0.1,) * 8, 0.3)
    window.control_button.click()
    assert window.calibration is not None
    assert window.control_button.text() == "보정 취소"
    window.control_button.click()
    assert window.calibration is None
    assert window.control_button.text() == "제어 시작 · 18점 보정"
    assert not window.input.active and not window.input.backend.events


def test_modes_remain_exclusive_and_follow_controller_state(window):
    window.mode_buttons[ControlMode.DRAG].click()
    assert window.input.mode == ControlMode.DRAG
    assert {mode for mode, button in window.mode_buttons.items() if button.isChecked()} == {
        ControlMode.DRAG
    }
    window.input.set_mode(ControlMode.PRECISION)
    window.tick()
    assert not any(button.isChecked() for button in window.mode_buttons.values())
    window.input.set_mode(ControlMode.NORMAL)
    window.tick()
    assert window.mode_buttons[ControlMode.NORMAL].isChecked()
    assert not window.input.backend.events


def test_keyboard_mode_selection_has_same_feedback(window):
    button = window.mode_buttons[ControlMode.SCROLL]
    window.controls_scroll.ensureWidgetVisible(button)
    button.setFocus()
    QTest.keyClick(button, Qt.Key.Key_Space)
    assert window.input.mode == ControlMode.SCROLL
    assert button.isChecked() and button.hasFocus()


def test_gaze_hit_testing_handles_nested_scroll_buttons(window):
    button = window.mode_buttons[ControlMode.NORMAL]
    window.controls_scroll.ensureWidgetVisible(button)
    QApplication.processEvents()
    center = button.mapToGlobal(button.rect().center())
    point = center.x() * window.dpr, center.y() * window.dpr
    assert window.toolbar_button(point) is button
    button.setEnabled(False)
    assert window.toolbar_button(point) is None


def test_clipped_buttons_cannot_be_activated_by_gaze(window):
    window.resize(460, 520)
    window.preparation_toggle.click()
    QApplication.processEvents()
    window.controls_scroll.verticalScrollBar().setValue(0)
    button = window.camera_button
    center = button.mapToGlobal(button.rect().center())
    assert (
        not window.controls_scroll.viewport()
        .rect()
        .contains(button.mapTo(window.controls_scroll.viewport(), button.rect().center()))
    )
    assert window.toolbar_button((center.x() * window.dpr, center.y() * window.dpr)) is not button


def test_setup_progress_requires_fresh_tracking_and_current_session_calibration(window):
    window.timer.stop()
    window.profile = SimpleNamespace()
    window.refresh_control_ui()
    assert [step.accessibleDescription() for step in window.workflow_steps] == [
        "카메라: 현재 단계",
        "보정: 대기",
        "제어: 대기",
    ]
    assert window.state_badge.text() == "카메라 대기"
    window.latest = FrameObservation(time.monotonic(), 1, (0.1,) * 8, 0.3)
    window.refresh_control_ui()
    assert [step.accessibleDescription() for step in window.workflow_steps] == [
        "카메라: 완료",
        "보정: 현재 단계",
        "제어: 대기",
    ]
    assert window.state_badge.text() == "보정 대기"
    assert window.control_button.text() == "제어 시작 · 18점 보정"
    window.session_calibrated = True
    window.refresh_control_ui()
    assert [step.accessibleDescription() for step in window.workflow_steps] == [
        "카메라: 완료",
        "보정: 완료",
        "제어: 현재 단계",
    ]
    assert window.state_badge.text() == "시작 준비됨"
    assert window.control_button.text() == "제어 시작"
    window.latest = None
    window.refresh_control_ui()
    assert [step.property("phase") for step in window.workflow_steps] == [
        "current",
        "upcoming",
        "upcoming",
    ]
    assert not window.input.active and window.input.backend.events == []


def test_blocked_camera_never_appears_completed_in_setup_progress(window, blocked_camera):
    window.start_camera()
    window.refresh_control_ui()
    assert [step.accessibleDescription() for step in window.workflow_steps] == [
        "카메라: 확인 필요",
        "보정: 대기",
        "제어: 대기",
    ]
    assert window.workflow_steps[0].property("phase") == "attention"
    assert not window.control_button.isEnabled()
    assert not window.input.active and window.input.backend.events == []


@pytest.mark.parametrize("width,height", [(380, 520), (460, 650), (900, 740)])
@pytest.mark.parametrize("ready", [False, True])
def test_setup_and_primary_action_fit_at_supported_window_sizes(window, width, height, ready):
    window.timer.stop()
    if ready:
        window.latest = FrameObservation(time.monotonic(), 1, (0.1,) * 8, 0.3)
        window.profile = SimpleNamespace()
        window.session_calibrated = True
        window.refresh_control_ui()
    window.resize(width, height)
    QApplication.processEvents()
    for step in window.workflow_steps:
        assert step.isVisible()
        assert window.status_card.rect().contains(
            step.mapTo(window.status_card, step.rect().topLeft())
        )
        assert window.status_card.rect().contains(
            step.mapTo(window.status_card, step.rect().bottomRight())
        )
        assert step.fontMetrics().horizontalAdvance(step.text()) + 12 <= step.width()
    assert window.control_button.width() == window.summary.width()
    assert window.control_button.height() >= 44
    assert window.rect().contains(
        window.control_button.mapTo(window, window.control_button.rect().bottomRight())
    )
    assert window.input.backend.events == []


def test_start_settings_and_zoom_stay_visible_in_short_window(window):
    window.resize(460, 520)
    QApplication.processEvents()
    fixed = [window.control_button, window.settings_button, window.zoom_button]
    for button in fixed:
        assert window.rect().contains(button.mapTo(window, button.rect().topLeft()))
        assert window.rect().contains(button.mapTo(window, button.rect().bottomRight()))
        assert button.height() >= 44


@pytest.mark.parametrize("label", ["9점 보정", "정밀 보정 · 25점"])
def test_preparation_disclosure_preserves_keyboard_and_gaze_access(window, label):
    assert not window.preparation_panel.isVisible()
    assert not window.details_panel.isVisible()
    button = window.preparation_toggle
    window.controls_scroll.ensureWidgetVisible(button)
    button.setFocus()
    QTest.keyClick(button, Qt.Key.Key_Space)
    QApplication.processEvents()
    assert window.preparation_panel.isVisible() and window.details_panel.isVisible()
    calibration_button = next(
        item for item in window.preparation_panel.findChildren(QPushButton) if item.text() == label
    )
    window.controls_scroll.ensureWidgetVisible(calibration_button)
    QApplication.processEvents()
    center = calibration_button.mapToGlobal(calibration_button.rect().center())
    assert (
        window.toolbar_button((center.x() * window.dpr, center.y() * window.dpr))
        is calibration_button
    )
    button.click()
    QApplication.processEvents()
    assert not window.preparation_panel.isVisible() and not window.details_panel.isVisible()
    assert (
        window.toolbar_button((center.x() * window.dpr, center.y() * window.dpr))
        is not calibration_button
    )
    assert not window.input.backend.events


def test_collapsed_diagnostics_do_not_hide_actionable_error(window):
    window.message = "카메라 프로세스가 종료되었습니다. 재시작하세요."
    window.tick()
    assert window.summary.text() == window.message
    assert window.summary.isVisible() and not window.details_panel.isVisible()
    assert window.status.text() == window.message


def test_privacy_block_uses_plain_notice_but_retains_full_diagnostics(window, blocked_camera):
    window.start_camera()
    window.tick()
    assert "카메라는 아직 사용하지 않습니다" in window.summary.text()
    assert window.status.text() == blocked_camera
    assert not window.input.active and window.camera is None
    assert not window.control_button.isEnabled()
    assert window.headline.text() == "카메라 사용 보류"
    assert window.state_badge.text() == "촬영 차단"


def test_default_disclosure_is_visible_without_scrolling(window):
    viewport = window.controls_scroll.viewport()
    button = window.preparation_toggle
    assert window.controls_scroll.verticalScrollBar().maximum() == 0
    assert viewport.rect().contains(button.mapTo(viewport, button.rect().topLeft()))
    assert viewport.rect().contains(button.mapTo(viewport, button.rect().bottomRight()))


def test_semantic_network_activity_stays_visible_with_diagnostics_collapsed(window, monkeypatch):
    thread = SimpleNamespace(is_alive=lambda: True)
    monkeypatch.setattr(window.online, "thread", thread)
    window.refresh_control_ui()
    assert window.network_status.isVisible() and not window.details_panel.isVisible()
    thread.is_alive = lambda: False
    window.refresh_control_ui()
    assert not window.network_status.isVisible()


@pytest.mark.parametrize("width", [380, 460, 900])
def test_network_indicator_does_not_move_gaze_targets(window, monkeypatch, width):
    window.timer.stop()
    window.resize(width, 650)
    QApplication.processEvents()
    buttons = [window.control_button, *window.mode_buttons.values(), window.zoom_button]
    positions = [button.mapToGlobal(button.rect().center()) for button in buttons]
    thread = SimpleNamespace(is_alive=lambda: True)
    monkeypatch.setattr(window.online, "thread", thread)
    for busy in (True, False, True, False):
        thread.is_alive = lambda value=busy: value
        window.refresh_control_ui()
        QApplication.processEvents()
        assert window.network_status.isVisible() == busy
        assert [button.mapToGlobal(button.rect().center()) for button in buttons] == positions
        if busy:
            assert window.rect().contains(
                window.network_status.mapTo(window, window.network_status.rect().topLeft())
            )
            assert window.rect().contains(
                window.network_status.mapTo(window, window.network_status.rect().bottomRight())
            )
    assert window.input.backend.events == []


def test_holding_gaze_on_disclosure_does_not_repeatedly_toggle_panel(window):
    button = window.preparation_toggle
    now = time.monotonic()
    assert not window.dwell.update(button, now)
    assert window.dwell.update(button, now + 0.81)
    button.click()
    assert window.preparation_panel.isVisible()
    assert not window.dwell.update(button, now + 2)
    assert not window.input.backend.events


@pytest.mark.parametrize("width", [380, 460, 719, 720, 900])
def test_workspace_adapts_without_losing_fixed_controls(window, width):
    window.resize(width, 740)
    QApplication.processEvents()
    assert window.sidebar.isVisible() == (width >= 720)
    assert window.control_panel.width() <= 560
    settings_action = window.settings_nav if width >= 720 else window.settings_button
    assert settings_action.isVisible()
    for widget in (
        window.control_panel,
        window.control_button,
        window.zoom_button,
        settings_action,
    ):
        assert window.rect().contains(widget.mapTo(window, widget.rect().topLeft()))
        assert window.rect().contains(widget.mapTo(window, widget.rect().bottomRight()))
    hidden_settings = window.settings_button if width >= 720 else window.settings_nav
    assert not hidden_settings.isVisible()
    center = hidden_settings.mapToGlobal(hidden_settings.rect().center())
    assert (
        window.toolbar_button((center.x() * window.dpr, center.y() * window.dpr))
        is not hidden_settings
    )


@pytest.mark.parametrize("width", [460, 900])
def test_settings_action_opens_settings_not_diagnostics(window, monkeypatch, width):
    opened = []

    def reject_settings(dialog):
        assert window.settings_open and not window.input.active
        assert dialog.parent() is window
        assert [dialog.tabs.tabText(index) for index in range(dialog.tabs.count())] == [
            "기본 조작",
            "Jev 도움",
        ]
        opened.append(dialog)
        return dialog.DialogCode.Rejected

    monkeypatch.setattr(SettingsDialog, "exec", reject_settings)
    window.resize(width, 740)
    QApplication.processEvents()
    button = window.settings_nav if width >= 720 else window.settings_button
    center = button.mapToGlobal(button.rect().center())
    assert window.toolbar_button((center.x() * window.dpr, center.y() * window.dpr)) is button
    button.setFocus()
    window.input.arm(True)
    QTest.keyClick(button, Qt.Key.Key_Space)
    QApplication.processEvents()
    assert len(opened) == 1
    assert not window.settings_open
    assert not window.preparation_toggle.isChecked()
    assert not window.preparation_panel.isVisible() and not window.details_panel.isVisible()
    assert not (window.directory / "settings.json").exists()
    assert not window.input.backend.events


def test_resize_keeps_exactly_one_settings_action_and_preserves_disclosure(window):
    window.preparation_toggle.click()
    for width in (900, 460, 720, 719, 900):
        window.resize(width, 740)
        QApplication.processEvents()
        visible_settings = [
            button
            for button in window.findChildren(QPushButton)
            if button.isVisible() and button.text() == "설정"
        ]
        assert visible_settings == [window.settings_nav if width >= 720 else window.settings_button]
        assert window.preparation_toggle.isChecked()
        assert window.preparation_panel.isVisible() and window.details_panel.isVisible()
    window.preparation_toggle.click()
    assert window.preparation_toggle.text() == "보정 및 상태 확인  +"
    assert not window.preparation_panel.isVisible() and not window.details_panel.isVisible()
    assert not any(button.text() == "보정 및 점검" for button in window.findChildren(QPushButton))
    assert not window.input.backend.events


def test_privacy_notice_disables_start_but_never_blocks_pause(window, blocked_camera):
    window.start_camera()
    window.refresh_control_ui()
    window.control_button.click()
    assert window.calibration is None and not window.input.active
    window.input.arm(True)
    window.refresh_control_ui()
    assert window.control_button.isEnabled()
    assert window.control_button.text() == "일시정지"
    window.control_button.click()
    assert not window.input.active and not window.input.backend.events


def test_zoom_action_name_follows_pending_capture_without_injecting_input(window):
    window.zoom_pending = True
    window.refresh_control_ui()
    assert window.zoom_button.text() == "확대 닫기"
    window.zoom_button.click()
    window.refresh_control_ui()
    assert window.zoom_button.text() == "정밀 확대"
    assert not window.zoom_pending and not window.input.backend.events


def test_changing_mode_cannot_clear_camera_blocked_ui_state(window, blocked_camera):
    window.start_camera()
    window.mode_buttons[ControlMode.DRAG].click()
    assert window.input.mode == ControlMode.DRAG
    assert window.headline.text() == "카메라 사용 보류"
    assert not window.control_button.isEnabled()
    assert window.camera_blocked and window.camera is None
    assert not window.input.backend.events


@pytest.mark.parametrize("width", [380, 900])
def test_mode_icons_preserve_labels_targets_and_selection_geometry(window, width):
    window.resize(width, 740)
    QApplication.processEvents()
    original = {mode: button.geometry() for mode, button in window.mode_buttons.items()}
    for mode, button in window.mode_buttons.items():
        assert not button.icon().isNull()
        assert button.accessibleName() == button.text()
        assert button.height() >= 44 and button.width() >= 44
        button.click()
        QApplication.processEvents()
        assert button.isChecked()
        assert {key: item.geometry() for key, item in window.mode_buttons.items()} == original
    assert not window.input.backend.events


def test_disclosure_fade_can_be_interrupted_without_reviving_hidden_controls(window, monkeypatch):
    # The offscreen Qt platform ignores setEffectEnabled(True); only its preference is mocked.
    monkeypatch.setattr(QApplication, "isEffectEnabled", lambda effect: True)
    window.preparation_toggle.click()
    frames = (window.preparation_panel, window.details_panel)
    assert all(frame.fade_animation.state() == QAbstractAnimation.State.Running for frame in frames)
    window.preparation_toggle.click()
    assert all(frame.isHidden() for frame in frames)
    assert all(frame.fade_animation.state() == QAbstractAnimation.State.Stopped for frame in frames)
    QTest.qWait(220)
    assert all(frame.isHidden() and frame.fade_effect.opacity() == 1.0 for frame in frames)
    assert not window.input.backend.events


def test_disclosure_uses_static_final_state_when_qt_animations_are_disabled(window, monkeypatch):
    monkeypatch.setattr(QApplication, "isEffectEnabled", lambda effect: False)
    window.preparation_toggle.click()
    for frame in (window.preparation_panel, window.details_panel):
        assert frame.isVisible() and frame.fade_effect.opacity() == 1.0
        assert frame.fade_animation.state() == QAbstractAnimation.State.Stopped
    assert not window.input.backend.events


def test_disclosure_fade_finishes_and_reopens_after_interruption(window, monkeypatch):
    monkeypatch.setattr(QApplication, "isEffectEnabled", lambda effect: True)
    window.preparation_toggle.click()
    window.preparation_toggle.click()
    window.preparation_toggle.click()
    QTest.qWait(220)
    for frame in (window.preparation_panel, window.details_panel):
        assert frame.isVisible() and frame.fade_effect.opacity() == 1.0
        assert frame.fade_animation.state() == QAbstractAnimation.State.Stopped
        frame.reveal(True)
        assert frame.fade_effect.opacity() == 1.0
        assert frame.fade_animation.state() == QAbstractAnimation.State.Stopped
    assert not window.input.backend.events


@pytest.mark.parametrize("width", [380, 460])
def test_compact_default_controls_fit_without_scrolling(window, width):
    window.resize(width, 650)
    QApplication.processEvents()
    viewport = window.controls_scroll.viewport()
    for button in (*window.mode_buttons.values(), window.wink_button, window.preparation_toggle):
        assert viewport.rect().contains(button.mapTo(viewport, button.rect().topLeft()))
        assert viewport.rect().contains(button.mapTo(viewport, button.rect().bottomRight()))
        assert button.height() >= 44
    assert window.controls_scroll.verticalScrollBar().maximum() == 0
    assert not window.input.backend.events


@pytest.mark.parametrize("field_name", ["camera_field", "smooth_field"])
def test_settings_number_steps_preserve_native_entry_limits_and_disabled_state(window, field_name):
    from gaze_mouse.settings import Settings

    dialog = SettingsDialog(Settings(), window)
    dialog.test_timer.stop()
    dialog.show()
    QApplication.processEvents()
    try:
        field = getattr(dialog, field_name)
        number = field.number
        original = number.value()
        field.increase.click()
        assert number.value() == pytest.approx(original + number.singleStep())
        field.decrease.click()
        assert number.value() == pytest.approx(original)
        number.setFocus()
        QTest.keyClick(number, Qt.Key.Key_Up)
        assert number.value() == pytest.approx(original + number.singleStep())
        number.setValue(number.minimum())
        assert not field.decrease.isEnabled() and field.increase.isEnabled()
        number.setValue(number.maximum())
        assert field.decrease.isEnabled() and not field.increase.isEnabled()
        number.setEnabled(False)
        assert not field.decrease.isEnabled() and not field.increase.isEnabled()
        number.setEnabled(True)
        assert field.decrease.isEnabled() and not field.increase.isEnabled()
        number.setReadOnly(True)
        assert not field.decrease.isEnabled() and not field.increase.isEnabled()
        field.decrease.click()
        assert number.value() == number.maximum()
        number.setReadOnly(False)
        assert field.decrease.isEnabled() and not field.increase.isEnabled()
        for button in (field.decrease, field.increase):
            assert button.width() >= 44 and button.height() >= 44
            assert "증가" in button.accessibleName() or "감소" in button.accessibleName()
            assert not button.autoDefault()
        assert not window.input.backend.events
    finally:
        dialog.reject()


def test_status_tone_follows_real_ui_state_and_keeps_accessible_text(window, blocked_camera):
    assert window.state_badge.property("tone") == "neutral"
    window.input.arm(True)
    window.refresh_control_ui()
    assert (window.state_badge.property("tone"), window.state_badge.text()) == (
        "positive",
        "제어 중",
    )
    window.pause()
    window.start_camera()
    window.refresh_control_ui()
    assert (window.state_badge.property("tone"), window.state_badge.text()) == (
        "warning",
        "촬영 차단",
    )
    assert window.state_badge.accessibleDescription() == window.state_badge.text()
    assert not window.input.backend.events and window.camera is None


def test_saved_calibration_assistance_explains_that_a_new_calibration_is_needed(
    window, monkeypatch
):
    from gaze_mouse.settings import Settings

    def accept(dialog):
        dialog.calibration_assist.setChecked(True)
        return dialog.DialogCode.Accepted

    monkeypatch.setattr(SettingsDialog, "exec", accept)
    window.open_settings()
    assert Settings.load(window.directory / "settings.json") == (
        Settings(calibration_assist=True),
        "",
    )
    assert "새 9점 보정" in window.message
    assert window.camera is None and window.calibration is None
    assert not window.input.active and not window.input.backend.events


@pytest.mark.parametrize("width", [380, 900])
def test_status_card_depth_preserves_the_primary_gaze_hit_area(window, width):
    window.resize(width, 650)
    QApplication.processEvents()
    button = window.control_button
    original = button.geometry()
    center = button.mapToGlobal(button.rect().center())
    point = center.x() * window.dpr, center.y() * window.dpr
    assert window.toolbar_button(point) is button
    effect = window.status_card.graphicsEffect()
    effect.setEnabled(False)
    QApplication.processEvents()
    assert button.geometry() == original and window.toolbar_button(point) is button
    effect.setEnabled(True)
    QApplication.processEvents()
    assert button.geometry() == original and window.toolbar_button(point) is button
    assert not window.input.backend.events


@pytest.mark.parametrize("name", ["wink", "calibration_assist", "jev", "consent", "forget"])
def test_settings_checkboxes_keep_visible_native_state_and_keyboard_activation(window, name):
    from gaze_mouse.settings import Settings

    dialog = SettingsDialog(Settings(), window)
    dialog.test_timer.stop()
    basic = name in ("wink", "calibration_assist")
    dialog.tabs.setCurrentIndex(0 if basic else 1)
    dialog.show()
    QApplication.processEvents()
    try:
        box = getattr(dialog, name)
        scroll = dialog.basic_scroll if basic else dialog.jev_scroll
        scroll.ensureWidgetVisible(box)
        box.setFocus()
        QApplication.processEvents()
        option = QStyleOptionButton()
        box.initStyleOption(option)
        indicator = box.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, option, box)
        before = box.grab().toImage()
        background = before.pixelColor(before.width() - 1, 0)
        assert any(
            before.pixelColor(x, y) != background
            for x in range(indicator.left(), indicator.right() + 1)
            for y in range(indicator.top(), indicator.bottom() + 1)
        )
        assert box.height() >= 44 and not box.isChecked()
        QTest.keyClick(box, Qt.Key.Key_Space)
        QApplication.processEvents()
        assert box.isChecked()
        if name == "calibration_assist":
            assert dialog.values() == Settings(calibration_assist=True)
        assert box.grab().toImage().copy(indicator) != before.copy(indicator)
        assert not window.input.backend.events
    finally:
        dialog.reject()
