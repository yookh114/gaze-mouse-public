"""Restricted native trial flow with model profiles/WFP/crypto, never real DLLs."""

import ctypes as c
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_camera_policy_journal import ProtectedCodecModel
from test_windows_camera_policy import PROFILE, NativeApiModel

from gaze_mouse import windows_camera_policy as policy
from gaze_mouse.windows_profile import WindowsProfile


def load_trial():
    path = Path(__file__).resolve().parents[1] / "scripts/check_policy_trial.py"
    spec = importlib.util.spec_from_file_location("policy_trial", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ProfileModel(WindowsProfile):
    def __init__(self, events):
        self.events = events
        self.failure = None
        self._used = False
        self.profile_created = self.profile_removed = self.retained_for_review = False
        self.userenv = SimpleNamespace(
            CreateAppContainerProfile=self.create, DeleteAppContainerProfile=self.delete
        )
        self.security = SimpleNamespace(FreeSid=lambda sid: events.append("free_sid"))

    def create(self, name, display, description, capabilities, count, sid):
        assert capabilities is None and count == 0
        assert name.startswith("GazeMouse.PolicyProbe.") and display == name
        self.events.append("profile_create")
        if self.failure == "create":
            return -2147024713
        sid._obj.value = 123
        return 0

    def delete(self, name):
        assert name == self.profile_name
        self.events.append("profile_delete")
        return -2147024891 if self.failure == "delete" else 0

    def sid_text(self, sid):
        assert sid.value == 123
        self.events.append("profile_sid")
        return PROFILE.sid


@pytest.fixture
def trial_model(monkeypatch):
    monkeypatch.setattr(c, "WinDLL", lambda *a, **kw: pytest.fail("No real DLL allowed"))
    trial = load_trial()
    events = []
    api, codec, profile = NativeApiModel(events), ProtectedCodecModel(), ProfileModel(events)
    codec.close = lambda: events.append("crypto_close")
    monkeypatch.setattr(trial, "WindowsJournalCodec", lambda: codec)
    monkeypatch.setattr(trial, "WindowsProfile", lambda: profile)
    monkeypatch.setattr(trial, "bind_native_api", lambda: api)
    monkeypatch.setattr(trial, "is_administrator", lambda: True)
    return trial, api, codec, profile, events


def test_exact_four_filters_are_read_back_and_removed_before_profile(trial_model, tmp_path):
    trial, api, _, profile, events = trial_model
    report = trial.check(tmp_path, approved=True)
    assert report["passed"] and report["finished"] and report["failures"] == []
    assert report["filter_count_added"] == 4
    assert [request.weight for request in api.sublayer_requests] == [0xFFFE]
    assert [request.flags for request in api.filter_requests] == [0x40] * 4
    assert not api.filters and not api.sublayers
    assert events.index("profile_sid") < events.index("open")
    assert events.index("read_filter") < events.index("commit")
    assert events.index("delete_filter") < events.index("delete_sublayer")
    assert events.index("close") < events.index("profile_delete") < events.index("crypto_close")
    assert profile.profile_removed and not profile.retained_for_review
    assert json.loads((tmp_path / "report.json").read_text()) == report
    forbidden = (
        "worker_launched",
        "camera_opened",
        "mediapipe_inference_requested",
        "network_probe_requested",
        "real_input_sent",
        "global_wfp_options_changed",
        "existing_firewall_rules_changed",
        "acl_changed",
        "application_native_gate_disabled",
        "network_privacy_verified",
    )
    assert all(report[key] is False for key in forbidden)
    assert "S-1-15-" not in json.dumps(report)


@pytest.mark.parametrize("approval", [False, None, 1, "yes"])
def test_approval_is_explicit_and_precedes_native_or_crypto(trial_model, tmp_path, approval):
    trial, _, codec, _, events = trial_model
    report = trial.check(tmp_path, approved=approval)
    assert report["passed"] is False
    assert report["failures"] == [
        {"stage": "preflight", "reason": "profile_filter_trial_requires_explicit_approval"}
    ]
    assert events == [] and codec.calls == []


def test_not_admin_performs_no_profile_filter_or_crypto_call(trial_model, tmp_path, monkeypatch):
    trial, _, codec, _, events = trial_model
    monkeypatch.setattr(trial, "is_administrator", lambda: False)
    report = trial.check(tmp_path, approved=True)
    assert report["failures"] == [
        {"stage": "administrator_check", "reason": "profile_filter_trial_requires_administrator"}
    ]
    assert events == [] and codec.calls == [] and not report["wfp_changes_attempted"]


def test_existing_profile_collision_never_grants_delete_or_wfp_authority(trial_model, tmp_path):
    trial, _, _, profile, events = trial_model
    profile.failure = "create"
    report = trial.check(tmp_path, approved=True)
    assert report["passed"] is False and not report["profile_created"]
    assert events == ["profile_create", "crypto_close"]


@pytest.mark.parametrize("operation", ["open", "begin", "add_sublayer", "add_filter", "commit"])
def test_preparation_failure_rolls_back_before_profile_removal(trial_model, tmp_path, operation):
    trial, api, _, profile, events = trial_model
    api.failure = operation
    report = trial.check(tmp_path, approved=True)
    assert not report["passed"] and report["failures"]
    assert report["owned_wfp_cleanup_verified"] and profile.profile_removed
    assert not api.filters and not api.sublayers
    assert events[-2:] == ["profile_delete", "crypto_close"]


def test_failed_protection_happens_before_engine_open_and_profile_is_removed(trial_model, tmp_path):
    trial, _, codec, profile, events = trial_model
    codec.failure = True
    report = trial.check(tmp_path, approved=True)
    assert not report["passed"] and report["owned_wfp_cleanup_verified"]
    assert "open" not in events and profile.profile_removed


def test_incompatible_ale_context_reports_native_error_and_rolls_back(
    trial_model, tmp_path, monkeypatch
):
    trial, api, _, profile, events = trial_model
    original = api.FwpmFilterAdd0

    def incompatible(handle, item, security, returned):
        item._obj.context.raw = 1 << 63
        return original(handle, item, security, returned)

    monkeypatch.setattr(api, "FwpmFilterAdd0", incompatible)
    report = trial.check(tmp_path, approved=True)
    assert report["failures"] == [
        {
            "stage": "add_filters",
            "reason": "camera_policy_filter_add_failed",
            "native_status": 0x8032002E,
        }
    ]
    assert report["filter_count_added"] == 0 and not report["passed"]
    assert not report["filter_readback_verified"] and report["owned_wfp_cleanup_verified"]
    assert profile.profile_removed and not profile.retained_for_review
    assert "commit" not in events and "abort" in events and not api.filters and not api.sublayers


def test_legacy_max_weight_request_reproduces_readback_failure_before_commit(
    trial_model, tmp_path, monkeypatch
):
    trial, api, _, profile, events = trial_model
    monkeypatch.setattr(policy, "SUBLAYER_WEIGHT", 0xFFFF)
    report = trial.check(tmp_path, approved=True)
    assert [request.weight for request in api.sublayer_requests] == [0xFFFF]
    assert report["failures"] == [
        {
            "stage": "precommit_readback",
            "reason": "camera_policy_sublayer_ownership_mismatch",
            "mismatched_fields": ["weight"],
            "sublayer_readback": {
                "key_matches": True,
                "flags": 0,
                "provider_present": False,
                "weight": 0xFFFE,
                "tag_size": len(b"gaze-camera-policy-v1\0") + 16,
                "tag_matches": True,
            },
        }
    ]
    assert report["filter_count_added"] == 4 and not report["passed"]
    assert report["owned_wfp_cleanup_verified"] and profile.profile_removed
    assert not api.filters and not api.sublayers
    assert "commit" not in events and "abort" in events


def test_legacy_zero_filter_flags_reproduce_indexed_readback_failure_before_commit(
    trial_model, tmp_path, monkeypatch
):
    trial, api, _, profile, events = trial_model
    monkeypatch.setattr(policy, "FWPM_FILTER_FLAG_INDEXED", 0)
    report = trial.check(tmp_path, approved=True)
    assert [request.flags for request in api.filter_requests] == [0] * 4
    assert report["failures"] == [
        {
            "stage": "precommit_readback",
            "reason": "camera_policy_filter_ownership_mismatch",
            "mismatched_fields": ["flags"],
            "filter_readback": {
                "key_matches": True,
                "identifier_matches": True,
                "flags": 0x40,
                "provider_present": False,
                "tag_size": len(b"gaze-camera-policy-v1\0") + 16,
                "tag_matches": True,
                "layer_matches": True,
                "sublayer_matches": True,
                "weight_type": 0,
                "action_type": 0x1001,
                "condition_count": 1,
                "conditions_present": True,
                "context_neutral": True,
            },
        }
    ]
    assert report["filter_count_added"] == 4 and not report["passed"]
    assert report["owned_wfp_cleanup_verified"] and profile.profile_removed
    assert not api.filters and not api.sublayers
    assert "commit" not in events and "abort" in events


def test_sublayer_mismatch_report_is_anonymous_and_cleanup_still_rolls_back(
    trial_model, tmp_path, monkeypatch
):
    trial, api, _, profile, events = trial_model
    original = api.FwpmSubLayerGetByKey0

    def changed(handle, key, returned):
        status = original(handle, key, returned)
        if status == 0:
            api.sublayers[key._obj.uuid()].weight = 123
        return status

    monkeypatch.setattr(api, "FwpmSubLayerGetByKey0", changed)
    report = trial.check(tmp_path, approved=True)
    assert report["failures"] == [
        {
            "stage": "precommit_readback",
            "reason": "camera_policy_sublayer_ownership_mismatch",
            "mismatched_fields": ["weight"],
            "sublayer_readback": {
                "key_matches": True,
                "flags": 0,
                "provider_present": False,
                "weight": 123,
                "tag_size": len(b"gaze-camera-policy-v1\0") + 16,
                "tag_matches": True,
            },
        }
    ]
    assert report["filter_count_added"] == 4 and not report["passed"]
    assert report["owned_wfp_cleanup_verified"] and profile.profile_removed
    assert not api.filters and not api.sublayers and "commit" not in events
    assert "abort" in events and "gaze-camera-policy-v1" not in json.dumps(report)
    assert PROFILE.sid not in json.dumps(report)


@pytest.mark.parametrize("operation", ["delete_filter", "delete_sublayer", "close"])
def test_uncertain_cleanup_retains_profile_and_metadata(trial_model, tmp_path, operation):
    trial, api, _, profile, events = trial_model
    api.failure = operation
    report = trial.check(tmp_path, approved=True)
    assert not report["passed"] and not report["owned_wfp_cleanup_verified"]
    assert report["profile_retained_for_review"] and profile.retained_for_review
    assert not profile.profile_removed and "profile_delete" not in events
    assert list(tmp_path.glob("*.dpapi"))
    assert report["failures"][0]["stage"] == "owned_wfp_cleanup"


def test_native_identity_mismatch_is_aborted_before_commit(trial_model, tmp_path, monkeypatch):
    trial, api, _, profile, events = trial_model
    original = api._return_filter

    def altered(native, returned):
        if native is not None:
            native.action.type = 0x1002
        return original(native, returned)

    monkeypatch.setattr(api, "_return_filter", altered)
    report = trial.check(tmp_path, approved=True)
    assert not report["passed"] and "commit" not in events and "abort" in events
    assert not api.filters and not api.sublayers and profile.profile_removed
    assert report["failures"] == [
        {
            "stage": "precommit_readback",
            "reason": "camera_policy_filter_ownership_mismatch",
            "mismatched_fields": ["action_type"],
            "filter_readback": {
                "key_matches": True,
                "identifier_matches": True,
                "flags": 0x40,
                "provider_present": False,
                "tag_size": len(b"gaze-camera-policy-v1\0") + 16,
                "tag_matches": True,
                "layer_matches": True,
                "sublayer_matches": True,
                "weight_type": 0,
                "action_type": 0x1002,
                "condition_count": 1,
                "conditions_present": True,
                "context_neutral": True,
            },
        }
    ]
    assert "sublayer_readback" not in report["failures"][0]
    assert PROFILE.sid not in json.dumps(report)
    assert "gaze-camera-policy-v1" not in json.dumps(report)


def test_filter_diagnostic_reports_multiple_mismatches_without_reading_conditions(
    trial_model, tmp_path, monkeypatch
):
    trial, api, _, profile, events = trial_model
    original_return = api._return_filter
    original_string_at = c.string_at
    read_sizes = []

    def altered(native, returned):
        if native is not None:
            native.flags = 0x60
            native.condition_count = 2
            native.conditions = None
            native.context.raw = 1
        return original_return(native, returned)

    def tracked_string_at(pointer, size):
        read_sizes.append(size)
        return original_string_at(pointer, size)

    monkeypatch.setattr(api, "_return_filter", altered)
    monkeypatch.setattr(c, "string_at", tracked_string_at)
    report = trial.check(tmp_path, approved=True)
    assert report["failures"] == [
        {
            "stage": "precommit_readback",
            "reason": "camera_policy_filter_ownership_mismatch",
            "mismatched_fields": ["flags", "condition_count", "conditions", "context"],
            "filter_readback": {
                "key_matches": True,
                "identifier_matches": True,
                "flags": 0x60,
                "provider_present": False,
                "tag_size": len(b"gaze-camera-policy-v1\0") + 16,
                "tag_matches": True,
                "layer_matches": True,
                "sublayer_matches": True,
                "weight_type": 0,
                "action_type": 0x1001,
                "condition_count": 2,
                "conditions_present": False,
                "context_neutral": False,
            },
        }
    ]
    assert report["filter_count_added"] == 4 and not report["passed"]
    assert report["owned_wfp_cleanup_verified"] and profile.profile_removed
    assert not api.filters and not api.sublayers
    assert "commit" not in events and "abort" in events
    assert 40 not in read_sizes


def test_cancellation_during_filter_add_also_rolls_back(trial_model, tmp_path, monkeypatch):
    trial, api, _, profile, events = trial_model
    monkeypatch.setattr(
        api, "FwpmFilterAdd0", lambda *args: (_ for _ in ()).throw(KeyboardInterrupt())
    )
    with pytest.raises(KeyboardInterrupt):
        trial.check(tmp_path, approved=True)
    assert "abort" in events and not api.filters and not api.sublayers and profile.profile_removed
    assert not json.loads((tmp_path / "report.json").read_text())["passed"]


def test_cancellation_during_cleanup_cannot_delete_profile(trial_model, tmp_path, monkeypatch):
    trial, api, _, profile, events = trial_model
    monkeypatch.setattr(
        api, "FwpmFilterDeleteByKey0", lambda *args: (_ for _ in ()).throw(KeyboardInterrupt())
    )
    with pytest.raises(KeyboardInterrupt):
        trial.check(tmp_path, approved=True)
    assert profile.retained_for_review and "profile_delete" not in events
    report = json.loads((tmp_path / "report.json").read_text())
    assert not report["passed"] and not report["owned_wfp_cleanup_verified"]


def test_existing_evidence_blocks_all_native_work(trial_model, tmp_path):
    trial, _, _, _, events = trial_model
    evidence = tmp_path / "report.json"
    evidence.write_text("previous evidence")
    with pytest.raises(FileExistsError):
        trial.check(tmp_path, approved=True)
    assert evidence.read_text() == "previous evidence" and events == []


def test_cancelled_launch_cannot_later_create_profile_or_trial_directory(
    trial_model, tmp_path, monkeypatch
):
    trial, _, _, _, events = trial_model
    directory = tmp_path / "scheduled-trial"
    directory.with_name(directory.name + ".cancelled").write_text("Cancelled before native launch")
    monkeypatch.setattr(
        sys,
        "argv",
        ["trial", "--allow-temporary-profile-filters", "--output-directory", str(directory)],
    )
    with pytest.raises(SystemExit) as error:
        trial.main()
    assert error.value.code == 2 and not directory.exists() and events == []


def test_profile_removal_failure_is_not_reported_as_success(trial_model, tmp_path):
    trial, api, _, profile, events = trial_model
    profile.failure = "delete"
    report = trial.check(tmp_path, approved=True)
    assert not report["passed"] and report["owned_wfp_cleanup_verified"]
    assert report["protected_journal_verified"] and not report["profile_removed"]
    assert not api.filters and not api.sublayers
    assert events.count("profile_delete") == 1 and events[-1] == "crypto_close"
    assert report["failures"][0]["stage"] == "remove_fresh_profile"


def test_interrupted_cleanup_owner_can_explicitly_retry_without_new_scope(trial_model, tmp_path):
    trial, api, _, _, events = trial_model
    codec = ProtectedCodecModel()
    journal = trial.ProtectedPolicyJournal(tmp_path, codec)
    engine = trial.WindowsCameraPolicy(
        trial.OwnershipPlan(PROFILE, trial.PolicyLifetime.NONPERSISTENT), journal, api=api
    )
    engine.open_nonpersistent()
    engine.begin()
    for layer in trial.LAYERS:
        engine.add(trial.PackageBlockFilter(layer, PROFILE.sid))
    engine.commit()
    api.failure = "delete_sublayer"
    with pytest.raises(trial.CameraPolicyError):
        engine.remove_owned_filters_and_close()
    assert engine._transaction and len(api.sublayers) == 1
    api.failure = None
    engine.remove_owned_filters_and_close()
    assert not api.filters and not api.sublayers and engine._closed
    count = len(events)
    engine.remove_owned_filters_and_close()
    assert len(events) == count


@pytest.mark.parametrize("arguments", [[], ["--allow-temporary-profile-filters"]])
def test_cli_rejects_missing_consent_or_existing_directory(
    trial_model, tmp_path, monkeypatch, arguments
):
    trial, _, _, _, events = trial_model
    monkeypatch.setattr(sys, "argv", ["trial", "--output-directory", str(tmp_path), *arguments])
    with pytest.raises(SystemExit) as error:
        trial.main()
    assert error.value.code == 2 and list(tmp_path.iterdir()) == [] and events == []
