"""Enabled experimental defaults must not bypass runtime consent or trust checks."""

import pytest
from PySide6.QtWidgets import QMessageBox

from gaze_mouse import app, protection_host, windows_camera_policy
from gaze_mouse.camera_network_policy_design import PolicyLifetime
from gaze_mouse.camera_session import CAPTURE_CONSENT_REQUIRED, CameraSession, CameraState
from gaze_mouse.tracking import CAMERA_PRIVACY_BLOCK
from gaze_mouse.windows_isolation import AppContainerPolicy, DeviceAccess


def test_enabled_default_still_refuses_capture_without_policy_consent(tmp_path, monkeypatch):
    assert not CAMERA_PRIVACY_BLOCK
    assert not protection_host.PROTECTION_HOST_ACTIVATION_BLOCK
    assert not windows_camera_policy.NATIVE_POLICY_ACTIVATION_BLOCK
    protection_host.require_activation()
    monkeypatch.setattr(CameraSession, "_run", lambda self: pytest.fail("No session work"))
    session = CameraSession(0, tmp_path, tmp_path)
    session.start()
    assert (session.state, session.poll(), session.is_alive(), session.diagnostics()) == (
        CameraState.FAILED,
        ("error", CAPTURE_CONSENT_REQUIRED),
        False,
        {},
    )


def test_enabled_native_factory_constructs_only_the_owned_policy_without_preparing_it(monkeypatch):
    api, journal = object(), object()
    monkeypatch.setattr(windows_camera_policy, "bind_native_api", lambda: api)
    plan = windows_camera_policy.OwnershipPlan(
        AppContainerPolicy("S-1-15-2-11-22-33-44-55-66-77", DeviceAccess.WEBCAM),
        PolicyLifetime.NONPERSISTENT,
    )
    owner = windows_camera_policy.native_camera_policy(plan, journal)
    assert (owner.plan, owner._journal, owner._api, owner._handle.value, owner._opened_once) == (
        plan,
        journal,
        api,
        None,
        False,
    )


def test_enabled_gui_defaults_to_cancel_and_discloses_unverified_status(window, monkeypatch):
    model = window.directory / "model.task"
    model.parent.mkdir(parents=True, exist_ok=True)
    model.write_bytes(b"not loaded")
    monkeypatch.setattr(app, "model_path", lambda: model)
    monkeypatch.setattr(app, "CameraSession", lambda *a, **kw: pytest.fail("No consent"))
    shown = []

    def cancel(dialog):
        shown.append(dialog.informativeText())
        button = next(b for b in dialog.buttons() if b.text() == "취소")
        assert dialog.defaultButton() is button and dialog.escapeButton() is button
        button.click()

    monkeypatch.setattr(QMessageBox, "exec", cancel)
    window.start_camera()
    assert (
        len(shown) == 1 and "실험용 활성화" in shown[0] and "검증을 마치지 않았습니다" in shown[0]
    )
    assert not window.camera_blocked and not window.camera_isolation_consent
    assert window.camera is None and not window.input.active


def test_enabled_helper_still_rejects_nonfrozen_source_invocation_before_runtime(monkeypatch):
    monkeypatch.setattr(protection_host.sys, "frozen", False, raising=False)
    monkeypatch.setattr(protection_host, "ProtectedRuntime", lambda: pytest.fail("No runtime"))
    with pytest.raises(ValueError, match="invalid_protection_host_invocation"):
        protection_host.main(
            [
                "--endpoint",
                r"\\.\pipe\GazeMouse-local-probe-" + "a" * 32,
                "--gui-pid",
                "42",
                "--session",
                "a" * 32,
            ]
        )
