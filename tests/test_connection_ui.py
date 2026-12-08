import time
from types import SimpleNamespace

import pytest
from keyring.errors import KeyringError
from PySide6.QtWidgets import QApplication, QDialogButtonBox

from gaze_mouse.online import ConnectionResult
from gaze_mouse.settings import Settings
from gaze_mouse.widgets import SettingsDialog


class FakeConnectionWorker:
    busy = False
    result = None

    def __init__(self):
        self.requests = []

    def start(self, key):
        if self.busy:
            return False
        self.requests.append(key)
        self.busy = True
        return True

    def finish(self, result):
        self.result, self.busy = result, False

    def poll(self):
        result, self.result = self.result, None
        return result


@pytest.fixture
def dialog(window):
    worker = FakeConnectionWorker()
    widget = SettingsDialog(Settings(), window, connection_worker=worker)
    widget.show()
    yield widget
    widget.reject()


def test_no_connection_without_explicit_consent_and_click(dialog):
    dialog.key.setText("fake-key")
    assert not dialog.test_button.isEnabled()
    dialog.test_connection()
    assert dialog.connection_worker.requests == []
    dialog.consent.setChecked(True)
    assert dialog.test_button.isEnabled()
    assert dialog.connection_worker.requests == []
    dialog.test_button.click()
    dialog.test_connection()
    assert dialog.connection_worker.requests == ["fake-key"]
    assert not dialog.test_button.isEnabled()
    assert "인터넷 사용 중" in dialog.test_status.text()


@pytest.mark.parametrize(("latency", "notice"), [(123, "500ms 이내"), (750, "500ms 초과")])
def test_success_shows_speed_without_enabling_jev_or_sending_input(dialog, window, latency, notice):
    dialog.key.setText("fake-key")
    dialog.consent.setChecked(True)
    dialog.test_button.click()
    dialog.connection_worker.finish(ConnectionResult(elapsed_ms=latency))
    dialog._poll_connection()
    assert "연결 성공" in dialog.test_status.text()
    assert notice in dialog.test_status.text()
    assert dialog.test_button.isEnabled()
    assert not dialog.jev.isChecked()
    assert not window.input.active and not window.input.backend.events
    assert not (window.directory / "settings.json").exists()


def test_entered_key_takes_precedence_over_saved_key(dialog, monkeypatch):
    def credentials():
        pytest.fail("Must not read credentials when an entered key exists")

    monkeypatch.setattr("gaze_mouse.widgets.CredentialStore", credentials)
    dialog.consent.setChecked(True)
    dialog.key.setText("  newly-entered-key  ")
    dialog.test_button.click()
    assert dialog.connection_worker.requests == ["newly-entered-key"]


def test_saved_key_is_read_only_on_click(dialog, monkeypatch):
    reads = []

    def get():
        reads.append(True)
        return "stored-key"

    monkeypatch.setattr("gaze_mouse.widgets.CredentialStore", lambda: SimpleNamespace(get=get))
    dialog.consent.setChecked(True)
    assert not reads
    dialog.test_button.click()
    assert reads == [True]
    assert dialog.connection_worker.requests == ["stored-key"]
    assert dialog.key.text() == ""


@pytest.mark.parametrize("failed_read", [False, True])
def test_missing_or_unreadable_key_never_sends_request(dialog, monkeypatch, failed_read):
    def get():
        if failed_read:
            raise KeyringError("private error details")
        return ""

    monkeypatch.setattr("gaze_mouse.widgets.CredentialStore", lambda: SimpleNamespace(get=get))
    dialog.consent.setChecked(True)
    dialog.test_button.click()
    assert dialog.connection_worker.requests == []
    assert "private" not in dialog.test_status.text()
    assert "API 키" in dialog.test_status.text()


def test_key_marked_for_deletion_cannot_be_tested(dialog):
    dialog.consent.setChecked(True)
    dialog.key.setText("fake-key")
    dialog.forget.setChecked(True)
    assert not dialog.test_button.isEnabled()
    dialog.test_connection()
    assert not dialog.connection_worker.requests


def test_expired_connection_result_is_ignored(dialog):
    dialog.consent.setChecked(True)
    dialog.key.setText("fake-key")
    dialog.test_button.click()
    dialog._test_started = time.monotonic() - 6
    dialog._poll_connection()
    assert "5초 초과" in dialog.test_status.text()
    assert not dialog.test_button.isEnabled()
    dialog.connection_worker.finish(ConnectionResult(elapsed_ms=100))
    dialog._poll_connection()
    assert "연결 성공" not in dialog.test_status.text()
    assert dialog.test_button.isEnabled()


def test_revoked_consent_discards_inflight_result(dialog):
    dialog.consent.setChecked(True)
    dialog.key.setText("fake-key")
    dialog.test_button.click()
    dialog.consent.setChecked(False)
    dialog.connection_worker.finish(ConnectionResult(elapsed_ms=100))
    dialog._poll_connection()
    assert "연결 성공" not in dialog.test_status.text()
    assert not dialog.test_button.isEnabled()


def test_disabled_test_explains_consent_and_busy_state_without_sending(dialog):
    assert "동의" in dialog.test_hint.text()
    dialog.test_button.click()
    assert dialog.connection_worker.requests == []
    dialog.consent.setChecked(True)
    dialog.key.setText("fake-key")
    assert dialog.test_button.isEnabled()
    dialog.test_button.click()
    assert "종료되면" in dialog.test_hint.text()
    assert not dialog.test_button.isEnabled()
    dialog.connection_worker.finish(ConnectionResult(elapsed_ms=100))
    dialog._poll_connection()
    assert dialog.test_button.isEnabled()
    assert "별도" in dialog.test_hint.text()


def test_close_and_reopen_does_not_duplicate_or_accept_old_request(dialog, window):
    dialog.consent.setChecked(True)
    dialog.key.setText("fake-key")
    dialog.test_button.click()
    dialog.reject()
    assert not dialog.test_timer.isActive()
    reopened = SettingsDialog(
        Settings(jev_consent=True), window, connection_worker=dialog.connection_worker
    )
    try:
        reopened.key.setText("another-key")
        reopened.test_connection()
        assert dialog.connection_worker.requests == ["fake-key"]
        dialog.connection_worker.finish(ConnectionResult(elapsed_ms=100))
        reopened._poll_connection()
        assert "연결 성공" not in reopened.test_status.text()
        assert reopened.test_button.isEnabled()
    finally:
        reopened.reject()


def test_error_display_never_uses_unrecognized_raw_error(dialog):
    dialog.consent.setChecked(True)
    dialog.key.setText("fake-key")
    dialog.test_button.click()
    dialog.connection_worker.finish(ConnectionResult(error="private unexpected response"))
    dialog._poll_connection()
    assert "private" not in dialog.test_status.text()
    assert dialog.test_button.isEnabled()


def test_network_indicator_survives_settings_close(window):
    worker = FakeConnectionWorker()
    window.connection_test = worker
    worker.start("fake-key")
    window.tick()
    assert "인터넷 사용 중" in window.status.text()
    assert window.network_status.isVisible() and not window.details_panel.isVisible()
    assert window.overlay.message == ""
    worker.finish(ConnectionResult(elapsed_ms=100))
    window.tick()
    assert "인터넷 사용 중" not in window.status.text()
    assert not window.network_status.isVisible()
    assert not window.input.active and not window.input.backend.events


def test_settings_tabs_preserve_unsaved_values_and_do_not_send_requests(dialog, window):
    dialog.camera.setValue(2)
    dialog.wink.setChecked(True)
    dialog.tabs.setCurrentIndex(1)
    dialog.key.setText("fake-unsaved-key")
    dialog.consent.setChecked(True)
    dialog.tabs.setCurrentIndex(0)
    assert dialog.camera.value() == 2 and dialog.wink.isChecked()
    assert dialog.key.text() == "fake-unsaved-key" and dialog.consent.isChecked()
    assert dialog.connection_worker.requests == []
    assert not (window.directory / "settings.json").exists()


def test_network_activity_is_visible_even_on_basic_settings_tab(dialog):
    dialog.tabs.setCurrentIndex(1)
    dialog.key.setText("fake-key")
    dialog.consent.setChecked(True)
    dialog.test_button.click()
    dialog.tabs.setCurrentIndex(0)
    assert "인터넷 사용 중" in dialog.tabs.tabText(1)
    dialog.connection_worker.finish(ConnectionResult(elapsed_ms=100))
    dialog._poll_connection()
    assert dialog.tabs.tabText(1) == "Jev 도움"


@pytest.mark.parametrize(("width", "height"), [(520, 440), (680, 680)])
def test_settings_text_scrolls_without_hiding_save_controls(dialog, width, height):
    dialog.resize(width, height)
    dialog.tabs.setCurrentIndex(1)
    dialog.test_status.setText(
        "연결 성공 · 750ms · 500ms 초과 · 실제 선택도 늦으면 확대 모드로 전환됩니다\n"
        "이번 시험의 API 응답만 확인했습니다. 실제 선택 정확도를 보장하지 않습니다."
    )
    for _ in range(3):
        QApplication.processEvents()
    scroll = dialog.jev_scroll
    scroll.ensureWidgetVisible(dialog.test_status)
    QApplication.processEvents()
    label = dialog.test_status
    assert label.height() >= label.heightForWidth(label.width())
    buttons = dialog.findChild(QDialogButtonBox)
    assert dialog.rect().contains(buttons.geometry())
    assert buttons.button(QDialogButtonBox.StandardButton.Save).isVisible()
    assert (
        scroll.viewport().rect().contains(label.mapTo(scroll.viewport(), label.rect().bottomLeft()))
    )
