"""Daily calorie and macro targets from body stats and a goal (ISC-31, ISC-32).

Pipeline: BMR -> TDEE -> goal calories -> macros. Pure functions, no I/O.

Formulas
- Mifflin-St Jeor (default): BMR = 10*kg + 6.25*cm - 5*age + 5 (male) / - 161 (female)
- Katch-McArdle (when body fat is known): BMR = 370 + 21.6 * lean_mass_kg,
  lean_mass_kg = kg * (1 - body_fat)
- TDEE = BMR * activity factor
- Goal: 1 kg of body mass ~ 7700 kcal, so a rate of r kg/week changes intake
  by r * 7700 / 7 = 1100 * r kcal/day (r < 0 loses weight)
- Macros: protein = g/kg * body weight, fat = share of target kcal,
  carb = what is left. 4 kcal/g protein and carb, 9 kcal/g fat.

Safety (ISC-32): the target never goes below BMR; when the goal would push it
lower, the target is clamped to BMR and a warning says so. The weekly rate
is capped at 1% of body weight.
"""

from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, model_validator

KCAL_PER_KG = 7700
KCAL_PER_G_PROTEIN = 4
KCAL_PER_G_CARB = 4
KCAL_PER_G_FAT = 9


class Activity(str, Enum):
    sedentary = "sedentary"  # desk job, little exercise
    light = "light"  # exercise 1-3 days/week
    moderate = "moderate"  # 3-5 days/week
    active = "active"  # 6-7 days/week
    very_active = "very_active"  # hard daily training or physical job


ACTIVITY_FACTOR: dict[Activity, float] = {
    Activity.sedentary: 1.2,
    Activity.light: 1.375,
    Activity.moderate: 1.55,
    Activity.active: 1.725,
    Activity.very_active: 1.9,
}


class BodyStats(BaseModel):
    sex: Literal["male", "female"]
    age: int = Field(ge=18, le=100, description="years")
    weight: float = Field(gt=0, description="kg")
    height: float = Field(gt=0, description="cm")
    body_fat: float | None = Field(
        default=None,
        gt=0,
        lt=1,
        description="fraction, e.g. 0.15; enables Katch-McArdle",
    )
    activity: Activity


class Goal(BaseModel):
    rate_kg_per_week: float = Field(
        default=0.0, description="negative = lose, 0 = maintain, positive = gain"
    )
    protein_g_per_kg: float = Field(default=1.8, gt=0, le=3.0)
    fat_share: float = Field(
        default=0.25, ge=0.15, le=0.45, description="share of target kcal"
    )


class Targets(BaseModel):
    bmr: float
    bmr_formula: Literal["mifflin_st_jeor", "katch_mcardle"]  # same as BmrFormula
    tdee: float
    calories: float
    protein: float = Field(description="grams")
    carb: float = Field(description="grams")
    fat: float = Field(description="grams")
    warnings: list[str] = []


# --- step 1: BMR ---------------------------------------------------------


def bmr_mifflin(stats: BodyStats) -> float:
    """Worked example. Male 70 kg, 175 cm, 25 y:
    10*70 + 6.25*175 - 5*25 + 5 = 700 + 1093.75 - 125 + 5 = 1673.75
    """
    base = 10 * stats.weight + 6.25 * stats.height - 5 * stats.age
    return base + (5 if stats.sex == "male" else -161)


def bmr_katch(stats: BodyStats) -> float:
    """Male 70 kg at 15% fat: lean mass 59.5 kg, 370 + 21.6 * 59.5 = 1655.2"""
    if stats.body_fat is None:
        raise ValueError("Katch-McArdle needs body_fat")
    lean_mass = stats.weight * (1 - stats.body_fat)
    return 370 + 21.6 * lean_mass


BmrFormula = Literal["mifflin_st_jeor", "katch_mcardle"]


def bmr(stats: BodyStats) -> tuple[float, BmrFormula]:
    """Katch-McArdle when body fat is known (it uses lean mass), else Mifflin."""
    if stats.body_fat is not None:
        return bmr_katch(stats), "katch_mcardle"
    return bmr_mifflin(stats), "mifflin_st_jeor"


# --- step 2: TDEE --------------------------------------------------------


def tdee(bmr_kcal: float, activity: Activity) -> float:
    """1673.75 kcal at moderate activity: 1673.75 * 1.55 = 2594.3125"""
    return bmr_kcal * ACTIVITY_FACTOR[activity]


# --- step 3: goal calories ----------------------------------------------


def goal_delta(rate_kg_per_week: float) -> float:
    """-0.5 kg/week: -0.5 * 7700 / 7 = -550 kcal/day"""
    return rate_kg_per_week * KCAL_PER_KG / 7


# --- step 4: macros -----------------------------------------------------


def macros(calories: float, weight: float, goal: Goal) -> tuple[float, float, float]:
    """Return (protein_g, carb_g, fat_g). Protein is fixed by body weight,
    fat by its share of calories, carb takes what is left."""
    protein_g = goal.protein_g_per_kg * weight
    fat_kcal = goal.fat_share * calories
    carb_kcal = calories - protein_g * KCAL_PER_G_PROTEIN - fat_kcal
    if carb_kcal < 0:
        raise ValueError(
            f"protein and fat need {calories - carb_kcal:.0f} kcal, "
            f"more than the {calories:.0f} kcal target"
        )
    return protein_g, carb_kcal / KCAL_PER_G_CARB, fat_kcal / KCAL_PER_G_FAT


# --- all together -------------------------------------------------------


class TargetRequest(BaseModel):
    stats: BodyStats
    goal: Goal = Goal()

    @model_validator(mode="after")
    def rate_is_safe(self):
        if abs(self.goal.rate_kg_per_week) > 0.01 * self.stats.weight:
            raise ValueError("rate_kg_per_week is capped at 1% of body weight per week")
        return self


def compute_targets(req: TargetRequest) -> Targets:
    """BMR -> TDEE -> goal calories (never below BMR) -> macros."""
    bmr_kcal, formula = bmr(req.stats)
    tdee_kcal = tdee(bmr_kcal, req.stats.activity)
    calories = tdee_kcal + goal_delta(req.goal.rate_kg_per_week)
    warnings: list[str] = []
    if calories < bmr_kcal:
        warnings.append(
            f"goal asks for {calories:.0f} kcal/day, below BMR {bmr_kcal:.0f}; "
            "target raised to BMR, so weight changes slower than the goal rate"
        )
        calories = bmr_kcal
    protein, carb, fat = macros(calories, req.stats.weight, req.goal)
    return Targets(
        bmr=bmr_kcal,
        bmr_formula=formula,
        tdee=tdee_kcal,
        calories=calories,
        protein=protein,
        carb=carb,
        fat=fat,
        warnings=warnings,
    )
