"""Tests for evals.config: loading and validating run configs from YAML."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from evals.config import RunConfig, load_config, resolve

RUN_CONFIGS_DIR = Path(__file__).resolve().parents[2] / "configs" / "runs"

VALID_YAML = """\
model: claude-opus-5-5
effort: low
max_tokens: 16000
predictor: zero_shot_text
prompt_path: backend/evals/prompts/zero_shot_text/v1.txt
dataset_path: data/text_v0.1.jsonl
split: dev
max_samples: 5
"""


@pytest.fixture
def write_yaml(tmp_path):
    """Write dummy YAML text to a temp file (instead of rewrite real YAML file) and return its path."""

    def _write(text: str) -> Path:
        path = tmp_path / "config.yaml"
        path.write_text(text, encoding="utf-8")
        return path

    return _write


def test_load_valid_config(write_yaml):
    cfg = load_config(write_yaml(VALID_YAML))

    assert cfg == RunConfig(
        model="claude-opus-5-5",
        effort="low",
        max_tokens=16000,
        predictor="zero_shot_text",
        prompt_path=Path("backend/evals/prompts/zero_shot_text/v1.txt"),
        dataset_path=Path("data/text_v0.1.jsonl"),
        split="dev",
        max_samples=5,
    )


def test_max_samples_defaults_to_whole_split(write_yaml):
    cfg = load_config(write_yaml(VALID_YAML.replace("max_samples: 5\n", "")))

    assert cfg.max_samples is None


def test_max_cost_usd_defaults_to_no_cap(write_yaml):
    cfg = load_config(write_yaml(VALID_YAML))

    assert cfg.max_cost_usd is None


def test_max_cost_usd_is_loaded(write_yaml):
    cfg = load_config(write_yaml(VALID_YAML + "max_cost_usd: 2.5\n"))

    assert cfg.max_cost_usd == 2.5


def test_repo_config_paths_exist():
    """Paths in the committed baseline config point at real files."""
    cfg = load_config(RUN_CONFIGS_DIR / "baseline_text.yaml")

    assert resolve(cfg.prompt_path).is_file()
    assert resolve(cfg.dataset_path).is_file()


def test_accepts_str_path(write_yaml):
    path = write_yaml(VALID_YAML)

    assert load_config(str(path)) == load_config(path)


@pytest.mark.parametrize(
    "config_file",
    sorted(RUN_CONFIGS_DIR.glob("*.yaml")),
    ids=lambda p: p.name,
)
def test_repo_configs_are_valid(config_file):
    """Every run config committed under configs/runs/ must load without errors."""
    load_config(config_file)


@pytest.mark.parametrize(
    ("yaml_text", "bad_field"),
    [
        pytest.param(
            VALID_YAML.replace("effort: low", "effort: hihg"),
            "effort",
            id="invalid-effort",
        ),
        pytest.param(
            VALID_YAML.replace("max_tokens: 16000", "max_tokens: many"),
            "max_tokens",
            id="non-int-max-tokens",
        ),
        pytest.param(
            VALID_YAML.replace("model: claude-opus-5-5\n", ""),
            "model",
            id="missing-model",
        ),
        pytest.param(
            VALID_YAML.replace("split: dev", "split: train"),
            "split",
            id="invalid-split",
        ),
        pytest.param(
            VALID_YAML.replace("max_samples: 5", "max_samples: 0"),
            "max_samples",
            id="zero-max-samples",
        ),
        pytest.param(
            VALID_YAML + "max_cost_usd: 0\n", "max_cost_usd", id="zero-max-cost"
        ),
        pytest.param(
            VALID_YAML + "max_cost_usd: -1\n",
            "max_cost_usd",
            id="negative-max-cost",
        ),
        pytest.param(VALID_YAML + "modle: x\n", "modle", id="unknown-key"),
    ],
)
def test_invalid_config_raises(write_yaml, yaml_text, bad_field):
    with pytest.raises(ValidationError) as exc_info:
        load_config(write_yaml(yaml_text))

    error_fields = {err["loc"][0] for err in exc_info.value.errors()}
    assert bad_field in error_fields


def test_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_config(tmp_path / "does-not-exist.yaml")
