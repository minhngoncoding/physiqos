"""Tests for evals.metrics. Every expected value is computed by hand."""

import math

import pytest

from evals.metrics import (
    ape,
    bootstrap_ci,
    calibration,
    clarification_recall,
    mae,
    mape,
    mdape,
    mspe,
    no_false_rejection,
    non_food_detection,
    over_ask_rate,
    pass_rate,
    passes,
    schema_validity,
    share,
)

# --- ape ---------------------------------------------------------------


def test_ape_hand_computed():
    assert ape(100, 110) == pytest.approx(0.10)  # |110 - 100| / 100
    assert ape(200, 150) == pytest.approx(0.25)  # under-estimate is positive too


def test_ape_exact_prediction_is_zero():
    assert ape(300, 300) == 0


def test_ape_failed_sample_is_infinite():
    assert ape(100, None) == math.inf


@pytest.mark.parametrize("y", [0, -5])
def test_ape_rejects_non_positive_truth(y):
    with pytest.raises(ValueError):
        ape(y, 10)


# --- passes ------------------------------------------------------------


def test_passes_inside_and_outside_tolerance():
    # y = 400, tau = 10% -> allowed error = max(40, 30) = 40
    assert passes(400, 440, 0.10)
    assert not passes(400, 441, 0.10)
    assert passes(400, 360, 0.10)  # same rule below the truth


def test_passes_floor_protects_low_kcal():
    # Black coffee: y = 5, y_hat = 30 -> APE 500%, but |25| <= max(0.5, 30)
    assert passes(5, 30, 0.10)
    assert not passes(5, 36, 0.10)  # |31| > 30


def test_passes_zero_truth():
    # Non-food or water: y = 0 is fine here (no division)
    assert passes(0, 0, 0.10)
    assert not passes(0, 200, 0.10)


def test_passes_failed_sample_fails():
    assert not passes(100, None, 0.10)


# --- mdape -------------------------------------------------------------


def test_mdape_hand_computed():
    # APEs: 0.10, 0.20, 0.30 -> median 0.20
    pairs = [(100, 110), (100, 80), (100, 130)]
    assert mdape(pairs) == pytest.approx(0.20)


def test_mdape_ignores_y_below_50():
    # (5, 30) would be APE 5.0 and (0, 10) would divide by zero
    pairs = [(100, 110), (5, 30), (0, 10)]
    assert mdape(pairs) == pytest.approx(0.10)


def test_mdape_counts_failures_as_infinite():
    # APEs: 0.10, inf, 0.30 -> median 0.30 (the failure pushes it up)
    pairs = [(100, 110), (100, None), (100, 130)]
    assert mdape(pairs) == pytest.approx(0.30)


def test_mdape_none_when_no_sample_qualifies():
    assert mdape([(10, 12), (0, 0)]) is None
    assert mdape([]) is None


# --- mape --------------------------------------------------------------


def test_mape_hand_computed():
    # APEs: 0.10, 0.20, 0.60 -> mean 0.30 (median would be 0.20)
    pairs = [(100, 110), (100, 80), (100, 160)]
    assert mape(pairs) == pytest.approx(0.30)


def test_mape_ignores_y_below_50():
    assert mape([(100, 110), (5, 30)]) == pytest.approx(0.10)


def test_mape_failure_makes_it_infinite():
    assert mape([(100, 110), (100, None)]) == math.inf


def test_mape_none_when_no_sample_qualifies():
    assert mape([(10, 12)]) is None


# --- mspe --------------------------------------------------------------


def test_mspe_hand_computed():
    # signed: +0.10, -0.20, -0.30 -> mean -0.1333 (under-estimates)
    pairs = [(100, 110), (100, 80), (100, 70)]
    assert mspe(pairs) == pytest.approx(-0.4 / 3)


def test_mspe_errors_cancel_out():
    # +20% and -20%: big errors, zero bias. Why MdAPE and MSPE are both needed.
    assert mspe([(100, 120), (100, 80)]) == pytest.approx(0.0)


def test_mspe_skips_failures_and_low_y():
    pairs = [(100, 90), (100, None), (5, 30)]
    assert mspe(pairs) == pytest.approx(-0.10)


def test_mspe_none_when_only_failures():
    assert mspe([(100, None)]) is None


# --- pass_rate ---------------------------------------------------------


def test_pass_rate_hand_computed():
    # tau 10%: pass, fail (|50| > 40), pass via floor, failed sample
    pairs = [(400, 420), (400, 450), (5, 30), (300, None)]
    assert pass_rate(pairs, 0.10) == pytest.approx(2 / 4)


def test_pass_rate_none_when_empty():
    assert pass_rate([], 0.10) is None


# --- mae (macros, grams) ---------------------------------------------------


def test_mae_hand_computed():
    # |30 - 25| = 5, |0 - 4| = 4, |10 - 10| = 0 -> mean 3
    assert mae([(25, 30), (4, 0), (10, 10)]) == pytest.approx(3.0)


def test_mae_works_with_zero_truth():
    # 0 g carbs in chicken breast: no division, so no problem
    assert mae([(0, 2)]) == pytest.approx(2.0)


def test_mae_skips_failures():
    assert mae([(25, 30), (40, None)]) == pytest.approx(5.0)
    assert mae([(40, None)]) is None


# --- input handling (§5.5) -------------------------------------------------


def test_share_counts_failure_as_given():
    flags = [True, False, None, True]
    assert share(flags, failure_as=False) == pytest.approx(2 / 4)
    assert share(flags, failure_as=True) == pytest.approx(3 / 4)
    assert share([], failure_as=False) is None


def test_non_food_detection():
    # predicted is_food on 3 non-food samples: correct, wrong, failed
    assert non_food_detection([False, True, None]) == pytest.approx(1 / 3)


def test_no_false_rejection():
    # predicted is_food on food samples: one food wrongly rejected
    assert no_false_rejection([True, True, False, True]) == pytest.approx(3 / 4)


def test_clarification_recall_failure_is_a_miss():
    assert clarification_recall([True, None]) == pytest.approx(1 / 2)


def test_over_ask_rate_failure_counts_against_the_model():
    # lower is better, so a failure must push the rate UP, not down
    assert over_ask_rate([False, False, None, False]) == pytest.approx(1 / 4)


def test_schema_validity():
    assert schema_validity([True, True, False, True]) == pytest.approx(3 / 4)


# --- calibration (§5.6) ----------------------------------------------------


def test_calibration_buckets_and_edges():
    rows = [
        (0.2, False),
        (0.5, True),  # 0.5 goes to [0.5, 0.8), not [0, 0.5)
        (0.79, False),
        (0.8, True),  # 0.8 goes to the last bucket
        (1.0, True),  # 1.0 is included in the last bucket
        (None, False),  # failure: no confidence, left out
    ]
    result = calibration(rows)

    assert [b["n"] for b in result] == [1, 2, 2]
    assert [b["pass_rate"] for b in result] == [0.0, 0.5, 1.0]


def test_calibration_empty_bucket_is_none():
    result = calibration([(0.9, True)])
    assert result[0] == {"bucket": "[0.0, 0.5)", "n": 0, "pass_rate": None}


# --- bootstrap_ci ----------------------------------------------------------


def test_bootstrap_same_seed_same_interval():
    pairs = [(100, 100 + i) for i in range(20)]
    assert bootstrap_ci(pairs, mdape, seed=1) == bootstrap_ci(pairs, mdape, seed=1)


def test_bootstrap_interval_contains_the_point_estimate():
    pairs = [(100, 100 + 3 * i) for i in range(30)]  # APEs 0.00 .. 0.87
    low, high = bootstrap_ci(pairs, mdape)

    assert low <= mdape(pairs) <= high
    assert low < high


def test_bootstrap_constant_data_gives_zero_width():
    # every sample has APE 0.10: every resample too, so no uncertainty
    pairs = [(100, 110)] * 10
    low, high = bootstrap_ci(pairs, mdape)

    assert low == pytest.approx(0.10)
    assert high == pytest.approx(0.10)


def test_bootstrap_empty_is_none():
    assert bootstrap_ci([], mdape) is None
