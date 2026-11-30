"""Tests for evals.config: loading and validating run configs from YAML."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from evals.config import RunConfig, load_config

CONFIGS_DIR = Path(__file__).resolve().parents[2] / "configs"

VALID_YAML = """\
model: claude-opus-5-5
effort: low
max_tokens: 16000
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

    assert cfg == RunConfig(model="claude-opus-5-5", effort="low", max_tokens=16000)


def test_accepts_str_path(write_yaml):
    path = write_yaml(VALID_YAML)

    assert load_config(str(path)) == load_config(path)


@pytest.mark.parametrize(
    "config_file", sorted(CONFIGS_DIR.glob("*.yaml")), ids=lambda p: p.name
)
def test_repo_configs_are_valid(config_file):
    """Every config committed under configs/ must load without errors."""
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
