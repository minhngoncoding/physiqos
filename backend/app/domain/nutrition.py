from pydantic import BaseModel, Field, model_validator


class Nutrients(BaseModel):
    calories: float = Field(ge=0, description="kcal")
    protein: float = Field(ge=0, description="grams")
    carb: float = Field(ge=0, description="grams")
    fat: float = Field(ge=0, description="grams")


class FoodItem(BaseModel):
    name: str = Field(min_length=1, description="English food name")
    name_vi: str = Field(min_length=1, description="Vietnamese food name")
    weight: float = Field(
        gt=0,
        description="Estimated portion in grams, edible part only, "
        "in the state described by the user (cooked if not stated)",
    )
    nutrients: Nutrients = Field(
        description="Nutrients for this portion, not per 100 g"
    )
    confidence: float | None = Field(default=None, ge=0, le=1)


class NutritionEstimate(BaseModel):
    is_food: bool = Field(description="False if the input is not food at all")
    needs_clarification: bool = Field(
        description="True if the input is too ambiguous to estimate responsibly"
    )
    clarification_question: str | None = Field(
        default=None, description="Question for the user when needs_clarification"
    )
    confidence: float = Field(ge=0, le=1, description="Meal-level confidence")
    items: list[FoodItem]
    total: Nutrients | None = Field(
        default=None, description="Sum of items; null only when needs_clarification"
    )

    @model_validator(mode="after")
    def check_consistency(self):
        if self.needs_clarification and not self.clarification_question:
            raise ValueError("needs_clarification without clarification_question")
        if not self.is_food and self.items:
            raise ValueError("is_food=false must have no items")
        if self.is_food and not self.needs_clarification:
            if not self.items:
                raise ValueError("food estimate must have at least one item")
            if self.total is None:
                raise ValueError("food estimate must have a total")
        return self
