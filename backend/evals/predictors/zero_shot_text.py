import hashlib
from pathlib import Path

from app.domain.nutrition import NutritionEstimate
from evals.llm.base import LLMClient, LLMRequest, LLMResponse
from evals.predictors.base import Predictor


class ZeroShotTextPredictor(Predictor):
    def __init__(self, client: LLMClient, prompt_path: str | Path) -> None:
        self.client = client
        self.template = Path(prompt_path).read_text(encoding="utf-8")
        # Hash NỘI DUNG template (README §2), lấy 8 ký tự đầu
        self.prompt_hash = hashlib.sha256(self.template.encode("utf-8")).hexdigest()[:8]

    def predict(self, sample: dict) -> LLMResponse:
        prompt = self.template.replace("{input}", sample["input"])
        return self.client.complete(
            LLMRequest(prompt=prompt, output_schema=NutritionEstimate)
        )
