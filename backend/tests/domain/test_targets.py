"""Tests for app.domain.targets (ISC-31, ISC-32). Every expected value is computed by hand.

Toy people used throughout:
- AN:   male, 25 y, 70 kg, 175 cm, moderate.  Mifflin BMR = 1673.75
- BINH: female, 30 y, 60 kg, 165 cm, sedentary. Mifflin BMR = 600 + 1031.25 - 150 - 161 = 1320.25
"""

import pytest
from pydantic import ValidationError

from app.domain.targets import (
    Activity,
    BodyStats,
    Goal,
    TargetRequest,
    bmr,
    bmr_katch,
    bmr_mifflin,
    compute_targets,
    goal_delta,
    macros,
    tdee,
)

AN = BodyStats(sex="male", age=25, weight=70, height=175, activity=Activity.moderate)
BINH = BodyStats(
    sex="female", age=30, weight=60, height=165, activity=Activity.sedentary
)

# --- BMR ------------------------------------------------------------------


def test_mifflin_male_hand_computed():
    assert bmr_mifflin(AN) == pytest.approx(1673.75)


def test_mifflin_female_hand_computed():
    assert bmr_mifflin(BINH) == pytest.approx(1320.25)


def test_katch_hand_computed():
    lean = AN.model_copy(update={"body_fat": 0.15})
    # lean mass = 70 * 0.85 = 59.5; 370 + 21.6 * 59.5 = 370 + 1285.2 = 1655.2
    assert bmr_katch(lean) == pytest.approx(1655.2)


def test_katch_needs_body_fat():
    with pytest.raises(ValueError):
        bmr_katch(AN)


def test_bmr_picks_katch_only_when_body_fat_known():
    assert bmr(AN) == (pytest.approx(1673.75), "mifflin_st_jeor")
    assert bmr(AN.model_copy(update={"body_fat": 0.15})) == (
        pytest.approx(1655.2),
        "katch_mcardle",
    )


# --- TDEE -----------------------------------------------------------------


def test_tdee_moderate():
    assert tdee(1673.75, Activity.moderate) == pytest.approx(2594.3125)  # x 1.55


def test_tdee_sedentary():
    assert tdee(1320.25, Activity.sedentary) == pytest.approx(1584.3)  # x 1.2


# --- goal -----------------------------------------------------------------


@pytest.mark.parametrize(
    "rate, delta",
    [(-0.5, -550.0), (0.0, 0.0), (0.25, 275.0)],  # 7700 / 7 = 1100 kcal per kg/week
)
def test_goal_delta(rate, delta):
    assert goal_delta(rate) == pytest.approx(delta)


def test_rate_over_one_percent_of_weight_is_rejected():
    # ISC-32. AN weighs 70 kg, so the cap is 0.7 kg/week
    with pytest.raises(ValidationError):
        TargetRequest(stats=AN, goal=Goal(rate_kg_per_week=-0.8))


# --- macros ---------------------------------------------------------------


def test_macros_hand_computed():
    # 2044.3125 kcal, 70 kg, protein 1.8 g/kg, fat 25%
    # protein = 126 g (504 kcal); fat = 511.078125 kcal / 9 = 56.7865 g
    # carb = (2044.3125 - 504 - 511.078125) / 4 = 257.3086 g
    p, c, f = macros(2044.3125, 70, Goal())
    assert p == pytest.approx(126.0)
    assert f == pytest.approx(56.7865, abs=1e-3)
    assert c == pytest.approx(257.3086, abs=1e-3)


def test_macros_add_back_up_to_calories():
    p, c, f = macros(2044.3125, 70, Goal())
    assert 4 * p + 4 * c + 9 * f == pytest.approx(2044.3125)


def test_macros_refuse_negative_carb():
    # ISC-32. 1000 kcal, 100 kg at 3 g/kg = 1200 kcal of protein alone
    with pytest.raises(ValueError):
        macros(1000, 100, Goal(protein_g_per_kg=3.0))


# --- end to end -----------------------------------------------------------


def test_an_cutting_half_kilo_a_week():
    t = compute_targets(TargetRequest(stats=AN, goal=Goal(rate_kg_per_week=-0.5)))
    assert t.bmr_formula == "mifflin_st_jeor"
    assert t.tdee == pytest.approx(2594.3125)
    assert t.calories == pytest.approx(2044.3125)  # 2594.3125 - 550
    assert t.protein == pytest.approx(126.0)
    assert t.warnings == []


def test_target_never_below_bmr():
    # ISC-32. BINH: TDEE 1584.3, cut 0.6 kg/week = -660 -> 924.3 < BMR 1320.25
    t = compute_targets(TargetRequest(stats=BINH, goal=Goal(rate_kg_per_week=-0.6)))
    assert t.calories == pytest.approx(1320.25)
    assert len(t.warnings) == 1
    assert "BMR" in t.warnings[0]


def test_maintenance_equals_tdee():
    t = compute_targets(TargetRequest(stats=AN))
    assert t.calories == pytest.approx(t.tdee)
