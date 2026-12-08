"""API prices and the cost of one model call, in USD."""

from pathlib import Path

import yaml

from evals.config import REPO_ROOT
from evals.llm.base import LLMResponse

PRICES_PATH = REPO_ROOT / "backend/configs/pricing.yaml"

# {model: {"input_per_mtok": float, "output_per_mtok": float}}
Prices = dict[str, dict[str, float]]


def load_prices(path: Path = PRICES_PATH) -> Prices:
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def cost_usd(response: LLMResponse, price: dict[str, float]) -> float:
    """Cost of one call. Counts failed calls too: tokens used are still billed."""
    return (
        response.input_tokens * price["input_per_mtok"]
        + response.output_tokens * price["output_per_mtok"]
    ) / 1_000_000
