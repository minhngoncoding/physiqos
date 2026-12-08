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


def check_image(image: dict) -> Path:
    """Return the file of one dataset image, after checking it is the labeled file.

    Images are not in git, so the dataset's sha256 is the only link between a
    row and its bytes. A changed file would keep the same run id while the
    model sees different input: fail before any API call instead.
    """
    file = resolve(Path(image["path"]))
    if not file.is_file():
        raise FileNotFoundError(f"Image not found: {image['path']}")
    if hashlib.sha256(file.read_bytes()).hexdigest() != image["sha256"]:
        raise ValueError(f"Image changed since labeling (sha256 mismatch): {image['path']}")
    return file


def load_image(image: dict) -> ImageInput:
    """Read one dataset image (`path` relative to the repo root, plus `sha256`)."""
    file = check_image(image)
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
        images = [load_image(image) for image in sample["images"]]
        return self.client.complete(
            LLMRequest(
                prompt=self.template,
                images=images,
                output_schema=NutritionEstimate,
            )
        )
