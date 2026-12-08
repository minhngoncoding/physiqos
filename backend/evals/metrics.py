"""Eval metrics from eval-spec §5. Pure functions: numbers in, numbers out.

No file reading, no API calls: `score` selects the samples and builds the
inputs, these functions only compute.

Failed samples (API error, invalid schema, no total) are passed as `None`.
Rule: **a failure is never favorable.** Where it has a value it counts as the
worst one (inf APE, a fail, a miss). Where it has no meaning (bias, grams
error) it is left out, and it is already counted by pass_rate / schema_validity.
"""

import math
import random
import statistics
from collections.abc import Callable, Sequence

# Pass-rule tolerance per slice (eval-spec §6): text groups A–D, then image.
TOLERANCE = {
    "A": 0.10,
    "B": 0.15,
    "C": 0.20,
    "D": 0.25,
    "image_single": 0.20,
    "image_multi": 0.25,
}

PASS_FLOOR_KCAL = 30  # §5.1: absolute slack so near-zero items don't dominate
MIN_Y_FOR_PERCENT = 50  # §5.1: percentage metrics only for y >= 50 kcal

# §5.6: confidence buckets as [low, high). The last one includes 1.0.
CONFIDENCE_BUCKETS = [(0.0, 0.5), (0.5, 0.8), (0.8, 1.0)]

Pair = tuple[float, float | None]  # (y, y_hat)


def ape(y: float, y_hat: float | None) -> float:
    """Absolute percentage error |ŷ − y| / y. A failed sample gives inf."""
    if y <= 0:
        # Callers filter y >= 50 first. Reaching here is a bug: fail loudly.
        raise ValueError(f"APE is undefined for y={y}")
    if y_hat is None:
        return math.inf
    return abs(y_hat - y) / y


def passes(y: float, y_hat: float | None, tau: float) -> bool:
    """Pass rule: |ŷ − y| ≤ max(τ · y, 30 kcal). Works for y = 0 too."""
    if y_hat is None:
        return False
    return abs(y_hat - y) <= max(tau * y, PASS_FLOOR_KCAL)


def mdape(pairs: list[Pair]) -> float | None:
    """Median APE over samples with y >= 50 kcal. None if there are none."""
    errors = [ape(y, y_hat) for y, y_hat in pairs if y >= MIN_Y_FOR_PERCENT]
    if not errors:
        return None
    return statistics.median(errors)


def mape(pairs: list[Pair]) -> float | None:
    """Mean APE over samples with y >= 50 kcal. None if there are none.

    Reported next to MdAPE because it is sensitive to outliers: a single failed
    sample makes it inf, which is the honest answer for a mean.
    """
    errors = [ape(y, y_hat) for y, y_hat in pairs if y >= MIN_Y_FOR_PERCENT]
    if not errors:
        return None
    return statistics.mean(errors)


def mspe(pairs: list[Pair]) -> float | None:
    """Mean signed percentage error (ŷ − y) / y over y >= 50 kcal (§5.2).

    Negative = the model under-estimates. Failed samples are left out: a
    failure has no direction, so it cannot push the bias either way. They are
    already counted as fails by pass_rate and as inf by mdape/mape.
    """
    errors = [
        (y_hat - y) / y
        for y, y_hat in pairs
        if y >= MIN_Y_FOR_PERCENT and y_hat is not None
    ]
    if not errors:
        return None
    return statistics.mean(errors)


def pass_rate(pairs: list[Pair], tau: float) -> float | None:
    """Share of all samples (any y, failures included) that pass."""
    if not pairs:
        return None
    return sum(passes(y, y_hat, tau) for y, y_hat in pairs) / len(pairs)


# --- §5.3 Macro accuracy -------------------------------------------------


def mae(pairs: list[Pair]) -> float | None:
    """Mean absolute error in grams, for one macro (protein, carb or fat).

    Grams, not percentages: 0 g carbs in chicken breast makes a percentage
    undefined. Failed samples are left out (a failure has no gram error);
    schema_validity and pass_rate already count them.
    """
    errors = [abs(y_hat - y) for y, y_hat in pairs if y_hat is not None]
    if not errors:
        return None
    return statistics.mean(errors)


# --- §5.5 Input handling -------------------------------------------------


def share(flags: Sequence[bool | None], *, failure_as: bool) -> float | None:
    """Share of True. A failed sample (None) counts as `failure_as`.

    Pick `failure_as` so a failure is never favorable: False when True is the
    good outcome, True when True is the bad outcome.
    """
    if not flags:
        return None
    return sum(failure_as if f is None else f for f in flags) / len(flags)


def non_food_detection(is_food_on_non_food: Sequence[bool | None]) -> float | None:
    """Share of non-food samples answered with is_food = false. Target 100%."""
    rejected = [None if f is None else not f for f in is_food_on_non_food]
    return share(rejected, failure_as=False)


def no_false_rejection(is_food_on_food: Sequence[bool | None]) -> float | None:
    """Share of food samples answered with is_food = true. Target 100%."""
    return share(is_food_on_food, failure_as=False)


def clarification_recall(asked: Sequence[bool | None]) -> float | None:
    """Share of samples labelled expected_needs_clarification that got
    needs_clarification = true. Target >= 80%."""
    return share(asked, failure_as=False)


def over_ask_rate(asked_on_clear: Sequence[bool | None]) -> float | None:
    """Share of clear inputs (groups A, B) where the model still asked.
    Lower is better (target <= 10%), so a failure counts as asking."""
    return share(asked_on_clear, failure_as=True)


def schema_validity(first_attempt_ok: Sequence[bool]) -> float | None:
    """Share of samples valid on the first attempt. Target 100%."""
    return share(first_attempt_ok, failure_as=False)


# --- §5.6 Confidence calibration -----------------------------------------


def calibration(
    rows: Sequence[tuple[float | None, bool]],
) -> list[dict]:
    """Pass rate per confidence bucket. rows = (confidence, passed).

    Report only in v0.1 (no threshold). Higher buckets should pass more often.
    Samples without a confidence (failures) are left out.
    """
    out = []
    for i, (low, high) in enumerate(CONFIDENCE_BUCKETS):
        last = i == len(CONFIDENCE_BUCKETS) - 1
        passed = [
            p
            for c, p in rows
            if c is not None and low <= c and (c < high or (last and c <= high))
        ]
        out.append(
            {
                "bucket": f"[{low}, {high}{']' if last else ')'}",
                "n": len(passed),
                "pass_rate": sum(passed) / len(passed) if passed else None,
            }
        )
    return out


# --- Bootstrap confidence interval ---------------------------------------


def bootstrap_ci[T](
    samples: Sequence[T],
    metric: Callable[[list[T]], float | None],
    *,
    n_resamples: int = 1000,
    confidence: float = 0.95,
    seed: int = 0,
) -> tuple[float, float] | None:
    """Percentile bootstrap CI for any metric above.

    Draw len(samples) samples *with replacement*, compute the metric, repeat
    n_resamples times, take the middle `confidence` share of the results.
    Fixed seed: the same run always reports the same interval.
    """
    if not samples:
        return None
    rng = random.Random(seed)  # own generator: never touches global random
    values = []
    for _ in range(n_resamples):
        resample = rng.choices(samples, k=len(samples))
        value = metric(resample)
        if value is not None:  # e.g. a resample with no y >= 50
            values.append(value)
    if not values:
        return None
    values.sort()
    tail = (1 - confidence) / 2
    low = values[int(tail * len(values))]
    high = values[min(int((1 - tail) * len(values)), len(values) - 1)]
    return low, high
