import json
from collections import Counter

import pytest

from gaze_mouse.benchmark import BenchmarkSource, TargetingMethod, TargetTest, save_report


def test_three_methods_use_identical_balanced_targets():
    tests = [TargetTest(method, BenchmarkSource.MANUAL) for method in TargetingMethod]
    assert all(test.sequence == tests[0].sequence for test in tests)
    assert Counter(tests[0].sequence) == {i: 4 for i in range(9)}
    assert len({test.target_set_id for test in tests}) == 1
    assert (
        TargetTest(TargetingMethod.DIRECT, BenchmarkSource.MANUAL, seed=2).sequence
        != tests[0].sequence
    )


def test_first_miss_cannot_be_retried_or_hidden_from_median():
    test = TargetTest(TargetingMethod.SEMANTIC, BenchmarkSource.GAZE_DECLARED)
    test.begin(10)
    assert test.select((test.target + 1) % 9, 10.4)
    assert not test.select(test.target, 10.5)
    test.begin(11)
    assert not test.expire(20.99)
    assert test.expire(21)
    assert not test.expire(22)
    test.begin(23)
    assert test.select(test.target, 23.1, keyboard=True)
    report = test.report()
    assert report["trials"] == [
        {"trial": 1, "outcome": "miss", "elapsed_ms": 400.0, "input_kind": "pointer"},
        {"trial": 2, "outcome": "timeout", "elapsed_ms": 10000, "input_kind": "none"},
        {"trial": 3, "outcome": "correct", "elapsed_ms": 100.0, "input_kind": "keyboard"},
    ]
    assert (report["correct"], report["misses"], report["timeouts"], report["keyboard_trials"]) == (
        1,
        1,
        1,
        1,
    )
    assert report["selection_median_ms"] == 400
    assert report["success_rate"] == 1 / 3
    assert not report["complete"]


def test_late_correct_selection_is_a_timeout():
    test = TargetTest(TargetingMethod.DIRECT, BenchmarkSource.MANUAL)
    test.begin(0)
    test.select(test.target, 11)
    assert test.report()["trials"] == [
        {"trial": 1, "outcome": "timeout", "elapsed_ms": 10000, "input_kind": "pointer"}
    ]


def test_complete_manual_test_never_becomes_gaze_or_release_evidence(tmp_path):
    test = TargetTest(TargetingMethod.MAGNIFY, BenchmarkSource.MANUAL, repeats=1)
    for i in range(9):
        test.begin(i)
        test.select(test.target, i + 0.2)
    assert test.complete
    with pytest.raises(RuntimeError, match="not_ready"):
        test.begin(10)
    path = tmp_path / "result.json"
    save_report(test, path)
    value = json.loads(path.read_text(encoding="utf-8"))
    assert value == test.report()
    assert value["success_rate"] == 1
    assert value["input_source_declared"] == "manual"
    assert value["input_source_independently_verified"] is False
    assert value["method_independently_verified"] is False
    assert value["release_acceptance_verified"] is False
    assert (
        value["camera_opened_by_test"]
        is value["real_input_sent_by_test"]
        is value["network_requested_by_test"]
        is False
    )
    before = path.read_bytes()
    with pytest.raises(ValueError, match="existing evidence"):
        save_report(test, path)
    assert path.read_bytes() == before


def test_report_has_only_anonymous_outcome_time_and_size_data():
    test = TargetTest(TargetingMethod.DIRECT, BenchmarkSource.GAZE_DECLARED)
    rectangles = [[i * 60, 100, 44, 44] for i in range(9)]
    test.set_layout(rectangles, 1)
    test.begin(0)
    test.select(None, 0.7)
    test.abort(layout_changed=True)
    report = test.report()
    assert report["layout"]["size_44px_exact"] is True
    assert (report["aborted"], report["layout_changed"], report["complete"]) == (True, True, False)
    assert set(report["layout"]) == {
        "id",
        "device_pixel_ratio",
        "nominal_size_px",
        "observed_sizes_px",
        "size_44px_exact",
        "measurement",
    }
    assert set(report["trials"][0]) == {"trial", "outcome", "elapsed_ms", "input_kind"}
    assert str(rectangles) not in json.dumps(report)
    with pytest.raises(RuntimeError):
        test.begin(1)


def test_dpi_rounding_does_not_claim_exact_44px():
    test = TargetTest(TargetingMethod.DIRECT, BenchmarkSource.MANUAL)
    test.set_layout([[i * 60, 100, 43.5, 43.5] for i in range(9)], 1.5)
    assert test.report()["layout"]["size_44px_exact"] is False


@pytest.mark.parametrize(
    "change",
    [
        {"seed": True},
        {"seed": -1},
        {"seed": 2**32},
        {"repeats": 0},
        {"repeats": 31},
        {"repeats": True},
    ],
)
def test_invalid_configuration_rejected(change):
    with pytest.raises(ValueError):
        TargetTest(TargetingMethod.DIRECT, BenchmarkSource.MANUAL, **change)


@pytest.mark.parametrize("now", [True, float("nan"), float("inf"), -1, "1"])
def test_bad_clock_never_records_success(now):
    test = TargetTest(TargetingMethod.DIRECT, BenchmarkSource.MANUAL)
    with pytest.raises(ValueError):
        test.begin(now)
    assert test.report()["trials"] == []


def test_clock_regression_does_not_consume_the_trial():
    test = TargetTest(TargetingMethod.DIRECT, BenchmarkSource.MANUAL)
    test.begin(2)
    with pytest.raises(ValueError, match="regressed"):
        test.select(test.target, 1)
    assert test.started == 2
    assert test.select(test.target, 3)


def test_empty_aborted_session_has_no_success_rate():
    test = TargetTest(TargetingMethod.DIRECT, BenchmarkSource.MANUAL)
    test.abort()
    assert (test.report()["success_rate"], test.report()["selection_median_ms"]) == (None, None)
