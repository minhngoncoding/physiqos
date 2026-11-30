from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict


class RunConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str
    effort: Literal["low", "medium", "high", "xhigh", "max"]
    max_tokens: int


def load_config(path: str | Path) -> RunConfig:
    text = Path(path).read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    return RunConfig.model_validate(data)
