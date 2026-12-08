import pytest

from gaze_mouse.benchmark import (
    CLICK_ATTRIBUTION,
    NATIVE_PIXEL_MEASUREMENT,
    BenchmarkSource,
    TargetingMethod,
    TargetTest,
)
from gaze_mouse.benchmark_compare import compare_target_reports


def _run(method, *, seed=1, shift=0, dpr=1.0, size=44, keyboard=False, miss=None, timeout=None):
    test = TargetTest(method, BenchmarkSource.GAZE_DECLARED, seed=seed, repeats=1)
    test.set_layout([[i * 60 + shift, 100, size, size] for i in range(9)], dpr)
    for index in range(9):
        now = index * 11
        test.begin(now)
        if index == timeout:
            test.expire(now + 10)
            continue
        target = (test.target + 1) % 9 if index == miss else test.target
        test.select(target, now + (index + 1) / 10, keyboard=keyboard and index == 0)
    return test.report()


def test_comparison_keeps_timeouts_and_pairs_first_attempt_misses():
    direct = _run(TargetingMethod.DIRECT)
    magnify = _run(TargetingMethod.MAGNIFY, miss=0)
    semantic = _run(TargetingMethod.SEMANTIC, miss=2, timeout=0)
    semantic.update(success_rate=1.0, correct=9, selection_median_ms=30)

    result = compare_target_reports(direct, magnify, semantic)

    assert result["methods"]["direct"]["observed_90_percent_success"]
    assert result["methods"]["semantic"] == {
        "correct": 7,
        "misses": 1,
        "timeouts": 1,
        "success_rate": 7 / 9,
        "observed_90_percent_success": False,
        "miss_rate": 1 / 9,
        "all_trials_median_ms": 600.0,
    }
    assert result["semantic_vs_magnify"] == {
        "semantic_only_misses": 1,
        "magnify_only_misses": 1,
        "miss_rate_difference": 0,
    }
    assert not result["release_acceptance_verified"]


@pytest.mark.parametrize("change", [{"seed": 2}, {"shift": 5}, {"dpr": 2.0}])
def test_different_target_order_or_layout_cannot_be_compared(change):
    direct = _run(TargetingMethod.DIRECT)
    magnify = _run(TargetingMethod.MAGNIFY)
    semantic = _run(TargetingMethod.SEMANTIC, **change)

    with pytest.raises(ValueError, match="일치해야"):
        compare_target_reports(direct, magnify, semantic)


def test_43_point_5_px_cannot_be_compared_even_with_an_exact_size_claim():
    direct = _run(TargetingMethod.DIRECT)
    magnify = _run(TargetingMethod.MAGNIFY)
    semantic = _run(TargetingMethod.SEMANTIC, dpr=1.5, size=43.5)
    semantic["layout"]["size_44px_exact"] = True

    with pytest.raises(ValueError, match="44×44px"):
        compare_target_reports(direct, magnify, semantic)


def test_keyboard_selection_cannot_be_counted_as_gaze():
    direct = _run(TargetingMethod.DIRECT, keyboard=True)
    magnify = _run(TargetingMethod.MAGNIFY)
    semantic = _run(TargetingMethod.SEMANTIC)

    with pytest.raises(ValueError, match="입력"):
        compare_target_reports(direct, magnify, semantic)


def test_pre_fix_reports_are_readable_but_cannot_be_mixed_with_release_position_reports():
    reports = [_run(method) for method in TargetingMethod]
    reports[0].pop("selection_hit_test")
    with pytest.raises(ValueError, match="판정 규칙"):
        compare_target_reports(*reports)
    for report in reports[1:]:
        report.pop("selection_hit_test")
    assert compare_target_reports(*reports)["selection_hit_test"] is None


def test_jev_timing_uses_only_tagged_received_releases_and_reports_unmatched():
    direct, magnify = [_run(method) for method in (TargetingMethod.DIRECT, TargetingMethod.MAGNIFY)]
    semantic = _run(TargetingMethod.SEMANTIC, miss=3, timeout=5)
    semantic["click_attribution"] = CLICK_ATTRIBUTION
    for index, trial in enumerate(semantic["trials"]):
        trial["received_click_path"] = (
            "jev" if index in (0, 3) else "magnified" if index == 2 else None
        )
    row = compare_target_reports(direct, magnify, semantic)["semantic_received_jev_releases"]
    assert (row["trials"], row["correct"], row["median_ms"]) == (2, 1, 250)
    assert row["completed_pointer_trials_without_a_matching_tag"] == 5
    semantic["trials"][5]["received_click_path"] = "jev"
    with pytest.raises(ValueError, match="클릭 경로"):
        compare_target_reports(direct, magnify, semantic)


def test_native_pixel_measurement_requires_the_same_windows_dpi_across_methods():
    reports = [_run(method) for method in TargetingMethod]
    for report in reports:
        report["layout"].update(measurement=NATIVE_PIXEL_MEASUREMENT, windows_dpi=144)
    assert compare_target_reports(*reports)["windows_dpi"] == 144
    reports[-1]["layout"]["windows_dpi"] = 120
    with pytest.raises(ValueError, match="일치해야"):
        compare_target_reports(*reports)
