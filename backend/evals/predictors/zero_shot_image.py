import hashlib
from pathlib import Path

from app.domain.nutrition import NutritionEstimate
from evals.config import resolve
from evals.llm.base import ImageInput, LLMClient, LLMRequest, LLMResponse
from evals.predictors.base import Predictor

# File suffix -> media type the API accepts. Anything else fails loudly.
MEDIA_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}


def load_image(path: str | Path) -> ImageInput:
    file = resolve(Path(path))
    suffix = file.suffix.lower()
    if suffix not in MEDIA_TYPES:
        raise ValueError(f"Unsupported image type {suffix!r}: {file}")
    return ImageInput(data=file.read_bytes(), media_type=MEDIA_TYPES[suffix])


class ZeroShotImagePredictor(Predictor):
    def __init__(self, client: LLMClient, prompt_path: str | Path) -> None:
        self.client = client
        self.template = Path(prompt_path).read_text(encoding="utf-8")
        self.prompt_hash = hashlib.sha256(self.template.encode("utf-8")).hexdigest()[:8]

    def predict(self, sample: dict) -> LLMResponse:
        images = [load_image(image["path"]) for image in sample["images"]]
        return self.client.complete(
            LLMRequest(
                prompt=self.template,
                images=images,
                output_schema=NutritionEstimate,
            )
        )
