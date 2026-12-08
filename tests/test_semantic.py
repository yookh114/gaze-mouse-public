import json

import httpx
import pytest

from gaze_mouse.core import Rect, TargetCandidate, TargetDecision, eligible
from gaze_mouse.semantic import JevClient, JevError, SemanticTargetResolver


def candidates():
    return [
        TargetCandidate("a", "OK", "Button", Rect(80, 80, 120, 120)),
        TargetCandidate("b", "Cancel", "Button", Rect(85, 80, 125, 120)),
    ]


def test_payload_explicit_allowlist():
    items = candidates() + [
        TargetCandidate("secret", "PASSWORD", "Button", Rect(80, 80, 120, 120), protected=True)
    ]
    body = JevClient.payload(items, (100, 100))
    assert "PASSWORD" not in json.dumps(body)
    state = json.loads(body["state"])
    assert set(state[0]) == {"id", "name", "role", "relative_bounds"}
    assert state[0]["relative_bounds"] == [-20, -20, 20, 20]


def test_http_contract():
    def respond(request):
        assert request.headers["authorization"] == "Bearer test"
        assert json.loads(request.content)["questions"]["target"]["type"] == "choice"
        return httpx.Response(
            200, json={"answers": {"target": {"choice": "c0", "confidence": 0.9}}}
        )

    result = JevClient("test", httpx.MockTransport(respond)).choose(candidates(), (100, 100))
    assert (result.candidate_id, result.confidence) == ("a", 0.9)


@pytest.mark.parametrize("status", [401, 429, 500])
def test_errors_are_sanitized(status):
    client = JevClient("secret", httpx.MockTransport(lambda _: httpx.Response(status)))
    with pytest.raises(JevError, match="^request_failed$"):
        client.choose(candidates(), (100, 100))


@pytest.mark.parametrize("choice,confidence", [("missing", 0.9), ("c0", 2), ("c0", "nan")])
def test_invalid_response(choice, confidence):
    client = JevClient(
        "key",
        httpx.MockTransport(
            lambda _: httpx.Response(
                200, json={"answers": {"target": {"choice": choice, "confidence": confidence}}}
            )
        ),
    )
    with pytest.raises(JevError):
        client.choose(candidates(), (100, 100))


@pytest.mark.parametrize("mode", ["stale", "moved", "changed", "low", "cancelled"])
def test_reject_unsafe_decisions(mode):
    resolver = SemanticTargetResolver()
    items, gaze, screen = candidates(), (100, 100), Rect(0, 0, 1000, 1000)
    assert resolver.inspect(items, gaze, screen, 1)[0] == "wait"
    assert resolver.inspect(items, gaze, screen, 1.3)[0] == "request"
    generation = resolver.pending.generation
    now = 1.9 if mode == "stale" else 1.4
    if mode == "moved":
        gaze = (200, 200)
    if mode == "changed":
        items = items[:1]
    if mode == "cancelled":
        resolver.cancel()
    decision = TargetDecision("a", 0.5 if mode == "low" else 0.9, now)
    assert resolver.accept(generation, decision, items, gaze, now) is None


def test_valid_decision():
    resolver = SemanticTargetResolver()
    items, gaze, screen = candidates(), (100, 100), Rect(0, 0, 1000, 1000)
    resolver.inspect(items, gaze, screen, 1)
    resolver.inspect(items, gaze, screen, 1.3)
    assert (
        resolver.accept(
            resolver.pending.generation, TargetDecision("a", 0.9, 1.4), items, gaze, 1.4
        )
        == items[0]
    )


def test_ineligible_controls_removed():
    items = [
        TargetCandidate("a", "text", "Edit", Rect(0, 0, 10, 10)),
        TargetCandidate("b", "disabled", "Button", Rect(0, 0, 10, 10), enabled=False),
    ]
    assert eligible(items, (5, 5), Rect(0, 0, 100, 100)) == []


def test_empty_results_need_stability_before_opening_precision_and_motion_restarts_wait():
    resolver = SemanticTargetResolver()
    screen = Rect(0, 0, 1000, 1000)
    assert resolver.inspect([], (100, 100), screen, 1) == ("wait", None)
    assert resolver.inspect([], (100, 100), screen, 1.249) == ("wait", None)
    assert resolver.inspect([], (126, 100), screen, 1.25) == ("wait", None)
    assert resolver.inspect([], (126, 100), screen, 1.499) == ("wait", None)
    assert resolver.inspect([], (126, 100), screen, 1.5) == ("precision", None)
    assert resolver.pending is None


def test_time_without_candidates_is_not_credited_to_new_ambiguous_candidate_stability():
    resolver = SemanticTargetResolver()
    gaze, screen = (100, 100), Rect(0, 0, 1000, 1000)
    resolver.inspect([], gaze, screen, 1)
    assert resolver.inspect(candidates(), gaze, screen, 1.5) == ("wait", None)
    assert resolver.inspect(candidates(), gaze, screen, 1.749) == ("wait", None)
    assert resolver.inspect(candidates(), gaze, screen, 1.75) == ("request", None)


@pytest.mark.parametrize("second", [None, Rect(230, 80, 270, 120)])
def test_clear_candidate_outside_gaze_uses_precision_without_creating_jev_job(second):
    resolver = SemanticTargetResolver()
    items = [TargetCandidate("a", "OK", "Button", Rect(80, 80, 120, 120))]
    if second is not None:
        items.append(TargetCandidate("b", "Cancel", "Button", second))
    gaze, screen = (140, 100), Rect(0, 0, 1000, 1000)
    assert resolver.inspect(items, gaze, screen, 1) == ("wait", None)
    assert resolver.inspect(items, gaze, screen, 1.25) == ("precision", None)
    assert resolver.pending is None


def test_two_close_scores_outside_both_controls_still_request_jev_after_stability():
    resolver = SemanticTargetResolver()
    items = [
        TargetCandidate("a", "OK", "Button", Rect(100, 80, 110, 120)),
        TargetCandidate("b", "Cancel", "Button", Rect(150, 80, 160, 120)),
    ]
    gaze, screen = (130, 100), Rect(0, 0, 1000, 1000)
    assert resolver.inspect(items, gaze, screen, 1) == ("wait", None)
    assert resolver.inspect(items, gaze, screen, 1.249) == ("wait", None)
    assert resolver.pending is None
    assert resolver.inspect(items, gaze, screen, 1.25) == ("request", None)
    assert resolver.pending.candidates == tuple(items)


@pytest.mark.parametrize("second", [None, Rect(230, 80, 270, 120)])
def test_clear_candidate_containing_gaze_remains_local_without_jev(second):
    resolver = SemanticTargetResolver()
    items = [TargetCandidate("a", "OK", "Button", Rect(80, 80, 120, 120))]
    if second is not None:
        items.append(TargetCandidate("b", "Cancel", "Button", second))
    gaze, screen = (100, 100), Rect(0, 0, 1000, 1000)
    resolver.inspect(items, gaze, screen, 1)
    assert resolver.inspect(items, gaze, screen, 1.25) == ("local", items[0])
    assert resolver.pending is None


@pytest.mark.parametrize("inside", [False, True])
def test_disambiguation_cancels_inflight_decision_even_with_small_gaze_motion(inside):
    resolver = SemanticTargetResolver()
    items = (
        [
            TargetCandidate("a", "OK", "Button", Rect(110, 80, 130, 120)),
            TargetCandidate("b", "Cancel", "Button", Rect(150, 80, 170, 120)),
        ]
        if inside
        else [
            TargetCandidate("a", "OK", "Button", Rect(100, 80, 110, 120)),
            TargetCandidate("b", "Cancel", "Button", Rect(150, 80, 160, 120)),
        ]
    )
    gaze = (140, 100) if inside else (130, 100)
    screen = Rect(0, 0, 1000, 1000)
    resolver.inspect(items, gaze, screen, 1)
    assert resolver.inspect(items, gaze, screen, 1.25) == ("request", None)
    generation = resolver.pending.generation
    moved = (125, 100) if inside else (120, 100)
    assert resolver.inspect(items, moved, screen, 1.3) == (
        ("local", items[0]) if inside else ("precision", None)
    )
    assert resolver.pending is None and resolver.generation > generation
    assert resolver.accept(generation, TargetDecision("b", 0.95, 1.35), items, moved, 1.35) is None
