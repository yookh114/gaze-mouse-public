import json
import time
from dataclasses import replace
from types import SimpleNamespace

import httpx
import pytest
from test_app import prepare_click

from gaze_mouse.core import ControlMode, Rect, TargetCandidate, TargetDecision
from gaze_mouse.semantic import (
    AssistanceDecision,
    JevClient,
    JevError,
    PendingSelection,
    SuggestedAction,
    SuggestedPrecision,
    SuggestedRisk,
)
from gaze_mouse.settings import Settings


def choices():
    return {
        "target": {"choice": "c0", "confidence": 0.95},
        "action": {"choice": "c0:double", "confidence": 0.92},
        "risk": {"choice": "review", "confidence": 0.9},
        "precision": {"choice": "snap", "confidence": 0.95},
    }


def items():
    return [TargetCandidate("local-runtime-id", "Delete", "ListItem", Rect(80, 80, 120, 120))]


def decision(candidate_id="local-runtime-id"):
    return AssistanceDecision(
        candidate_id,
        0.95,
        time.monotonic(),
        SuggestedAction.DOUBLE,
        0.92,
        SuggestedRisk.REVIEW,
        0.9,
        SuggestedPrecision.SNAP,
        0.95,
    )


def test_one_request_for_four_choices_with_no_additional_private_state():
    calls = []

    def respond(request):
        body = json.loads(request.content)
        calls.append(body)
        assert set(body) == {"model", "state", "questions"}
        assert set(body["questions"]) == {"target", "action", "risk", "precision"}
        assert all(q["type"] == "choice" for q in body["questions"].values())
        assert json.loads(body["state"]) == [
            {
                "id": "c0",
                "name": "Delete",
                "role": "ListItem",
                "relative_bounds": [-20, -20, 20, 20],
            }
        ]
        assert "local-runtime-id" not in request.content.decode()
        assert "PRIVATE" not in request.content.decode()
        return httpx.Response(200, json={"answers": choices()})

    private = [
        TargetCandidate("secret", "PRIVATE", role, Rect(80, 80, 120, 120))
        for role in ("Edit", "Document", "Pane")
    ] + [replace(items()[0], name="PRIVATE", protected=True)]
    actual = JevClient("test", httpx.MockTransport(respond)).choose(
        items() + private, (100, 100), assistance=True
    )
    assert replace(actual, timestamp=0) == replace(decision(), timestamp=0)
    assert len(calls) == 1


@pytest.mark.parametrize("field", ["target", "action", "risk", "precision"])
@pytest.mark.parametrize("failure", ["missing", "unknown", "boolean", "string", "range", "null"])
def test_invalid_assistance_never_returns_a_partial_plan(field, failure):
    answers = choices()
    if failure == "missing":
        del answers[field]
    elif failure == "unknown":
        answers[field]["choice"] = "execute_script"
    else:
        answers[field]["confidence"] = {
            "boolean": True,
            "string": "0.99",
            "range": 1.1,
            "null": None,
        }[failure]
    client = JevClient(
        "secret", httpx.MockTransport(lambda _: httpx.Response(200, json={"answers": answers}))
    )
    with pytest.raises(JevError, match="^request_failed$"):
        client.choose(items(), (100, 100), assistance=True)


def test_target_only_contract_remains_default():
    def respond(request):
        assert set(json.loads(request.content)["questions"]) == {"target"}
        return httpx.Response(200, json={"answers": choices()})

    result = JevClient("test", httpx.MockTransport(respond)).choose(items(), (100, 100))
    assert type(result) is TargetDecision


def test_action_for_another_candidate_is_discarded():
    answers = choices()
    answers["action"]["choice"] = "c1:double"
    candidates = items() + [replace(items()[0], id="other-local-id")]
    client = JevClient(
        "test", httpx.MockTransport(lambda _: httpx.Response(200, json={"answers": answers}))
    )
    result = client.choose(candidates, (100, 100), assistance=True)
    assert result.candidate_id == "local-runtime-id"
    assert result.action == SuggestedAction.UNKNOWN and result.action_confidence == 0


@pytest.mark.parametrize("failure", ["offline", "timeout", "late"])
def test_assistance_network_failure_and_total_deadline(monkeypatch, failure):
    clock = [100.0]
    monkeypatch.setattr("gaze_mouse.semantic.time.monotonic", lambda: clock[0])

    def respond(request):
        if failure == "offline":
            raise httpx.ConnectError("private network details", request=request)
        if failure == "timeout":
            raise httpx.ReadTimeout("private details", request=request)
        clock[0] += 0.51
        return httpx.Response(200, json={"answers": choices()})

    with pytest.raises(JevError, match="^(request_failed|deadline_exceeded)$"):
        JevClient("secret", httpx.MockTransport(respond)).choose(
            items(), (100, 100), assistance=True
        )


def test_advice_cannot_mark_unknown_risk_safe_or_recommend_double_for_buttons():
    candidate = replace(items()[0], role="Button")
    unknown = replace(decision(), risk=SuggestedRisk.UNKNOWN)
    assert "더블클릭" not in unknown.notice(candidate)
    assert "안전" not in unknown.notice(candidate)
    assert "직접 클릭" in unknown.notice(candidate)
    assert "두 차례 확인" not in unknown.notice(candidate)
    assert "더블클릭" in decision().notice(items()[0])
    assert "더블클릭" not in replace(decision(), action_confidence=0.79).notice(items()[0])


def test_settings_opt_in_and_legacy_migration(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{"version":1,"jev_enabled":true,"jev_consent":true}', encoding="utf-8")
    settings, warning = Settings.load(path)
    assert not warning and not settings.jev_assistance
    settings.jev_assistance = True
    settings.save(path)
    assert Settings.load(path) == (settings, "")
    settings.jev_consent = False
    settings.validate()
    assert not settings.jev_enabled and not settings.jev_assistance


def test_assistance_rejects_non_boolean_setting():
    with pytest.raises(ValueError):
        Settings(jev_assistance="yes").validate()


def prepare_response(window, monkeypatch, response=None):
    now, target = prepare_click(window, monkeypatch)
    window.pending_click = None
    window.candidates = [target]
    window.candidates_at = now
    window.candidates_window = 7
    window.settings.jev_enabled = window.settings.jev_consent = True
    window.settings.jev_assistance = True
    window.resolver.pending = PendingSelection(42, window.gaze, (target,), now)
    reply = response or decision(target.id)
    window.online = SimpleNamespace(busy=False, poll=lambda: (42, reply, ""))
    return now, target


def test_assistance_only_displays_advice_never_changes_mode_or_sends_input(window, monkeypatch):
    now, target = prepare_response(window, monkeypatch)
    window.service_tick(now)
    assert window.target == target
    assert "중요한 동작" in window.advice.text()
    assert window.input.mode == ControlMode.NORMAL
    assert window.input.backend.events == []
    window.pause()
    assert window.advice.text() == ""


@pytest.mark.parametrize("cause", ["magnify", "uncertain", "disabled", "stale", "moved", "changed"])
def test_unusable_assistance_falls_back_without_input(window, monkeypatch, cause):
    response = decision("button")
    if cause == "magnify":
        response = replace(response, precision=SuggestedPrecision.MAGNIFY)
    elif cause == "uncertain":
        response = replace(response, precision_confidence=0.79)
    now, target = prepare_response(window, monkeypatch, response)
    if cause == "disabled":
        window.settings.jev_assistance = False
    elif cause == "stale":
        now += 0.51
    elif cause == "moved":
        window.gaze = (200, 122)
    elif cause == "changed":
        window.candidates = [replace(target, name="Changed")]
    window.service_tick(now)
    assert window.zoom_pending
    assert window.target is None
    assert window.advice.text() == ""
    assert window.input.backend.events == []


def test_accepted_target_does_not_repeat_online_requests(window, monkeypatch):
    now, target = prepare_response(window, monkeypatch)
    window.service_tick(now)
    window.online = SimpleNamespace(request=lambda *a, **k: pytest.fail("Duplicate request"))
    window.semantic_tick(now + 0.1)
    assert window.target == target
    assert window.input.backend.events == []


def test_changed_target_clears_advice_and_requires_new_selection(window, monkeypatch):
    now, target = prepare_response(window, monkeypatch)
    window.service_tick(now)
    window.candidates = [replace(target, rect=Rect(200, 100, 244, 144))]
    window.semantic_tick(now + 0.1)
    assert window.target is None
    assert not window.advice.text()
    assert window.input.backend.events == []
