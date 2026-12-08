from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

# backend/evals/config.py -> parents[2] = repo root.
# Every path in a run config is relative to the repo root, so a run gives the
# same result whether it is started from the repo root or from backend/.
REPO_ROOT = Path(__file__).resolve().parents[2]


class RunConfig(BaseModel):
    """Everything that defines one eval run. Same config = same run."""

    model_config = ConfigDict(extra="forbid")

    # Model
    model: str
    effort: Literal["low", "medium", "high", "xhigh", "max"]
    max_tokens: int = Field(gt=0)

    # What to run. `predictor` is a plain str: the list of valid names lives
    # in one place only (the runner's registry), which checks it at startup.
    predictor: str
    prompt_path: Path
    dataset_path: Path
    split: Literal["dev", "test"]
    max_samples: int | None = Field(default=None, ge=1)  # None = whole split

    # Safety cap for one run, in USD. None = no cap. Not part of the run id:
    # it never changes what the model answers, it only decides when to stop.
    max_cost_usd: float | None = Field(default=None, gt=0)


def resolve(path: Path) -> Path:
    """Turn a config path (relative to the repo root) into an absolute path."""
    return path if path.is_absolute() else REPO_ROOT / path


def load_config(path: str | Path) -> RunConfig:
    text = Path(path).read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    return RunConfig.model_validate(data)
