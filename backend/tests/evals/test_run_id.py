"""Tests for evals.run_id: same inputs -> same id, any change -> new id."""

from pathlib import Path

import pytest

from evals.config import RunConfig
from evals.run_id import blocks_run, compute_run_id, file_hash

CONFIG = RunConfig(
    model="claude-opus-5-5",
    effort="low",
    max_tokens=16000,
    predictor="zero_shot_text",
    prompt_path=Path("p.txt"),
    dataset_path=Path("d.jsonl"),
    split="dev",
    max_samples=5,
)
PINNED = {"prompt_hash": "aaaa1111", "dataset_hash": "bbbb2222", "git_sha": "c0ffee"}


def test_same_inputs_same_id():
    assert compute_run_id(CONFIG, **PINNED) == compute_run_id(CONFIG, **PINNED)


def test_id_is_8_hex_chars():
    run_id = compute_run_id(CONFIG, **PINNED)

    assert len(run_id) == 8
    int(run_id, 16)  # raises if not hex


@pytest.mark.parametrize(
    "config_change",
    [
        {"model": "claude-sonnet-5-5"},
        {"effort": "high"},
        {"max_tokens": 8000},
        {"split": "test"},
        {"max_samples": None},
    ],
    ids=lambda c: next(iter(c)),
)
def test_config_change_gives_new_id(config_change):
    changed = CONFIG.model_copy(update=config_change)

    assert compute_run_id(changed, **PINNED) != compute_run_id(CONFIG, **PINNED)


@pytest.mark.parametrize("key", ["prompt_hash", "dataset_hash", "git_sha"])
def test_pinned_change_gives_new_id(key):
    changed = {**PINNED, key: "ffffffff"}

    assert compute_run_id(CONFIG, **changed) != compute_run_id(CONFIG, **PINNED)


def test_path_is_not_in_the_id():
    """Renaming a file without changing its content keeps the run id."""
    moved = CONFIG.model_copy(update={"dataset_path": Path("renamed.jsonl")})

    assert compute_run_id(moved, **PINNED) == compute_run_id(CONFIG, **PINNED)


def test_cost_cap_is_not_in_the_id():
    """A cost cap decides when a run stops, not what the model answers."""
    capped = CONFIG.model_copy(update={"max_cost_usd": 1.0})

    assert compute_run_id(capped, **PINNED) == compute_run_id(CONFIG, **PINNED)


def test_file_hash_follows_content_not_name(tmp_path):
    a = tmp_path / "text_v0.1.jsonl"
    b = tmp_path / "other_name.jsonl"
    a.write_text('{"id": "t001"}\n', encoding="utf-8")
    b.write_text('{"id": "t001"}\n', encoding="utf-8")

    assert file_hash(a) == file_hash(b)

    b.write_text('{"id": "t001 "}\n', encoding="utf-8")  # one extra character

    assert file_hash(a) != file_hash(b)


@pytest.mark.parametrize(
    ("line", "blocks"),
    [
        (" M backend/configs/runs/baseline_image.yaml", False),
        # First line after _git() strips the output: leading space gone.
        ("M backend/configs/runs/baseline_image.yaml", False),
        ("M backend/evals/run.py", True),
        ("?? backend/configs/runs/new.yaml", False),
        (" M backend/configs/pricing.yaml", False),
        (" M backend/evals/run.py", True),
        (" M backend/evals/prompts/zero_shot_image/v1.txt", True),
        (" M data/image_v0.1.jsonl", True),
        ("R  backend/configs/a.yaml -> backend/configs/runs/a.yaml", False),
        ("R  backend/evals/a.py -> backend/configs/a.py", True),
        # Non-ASCII or spaces: git quotes the path and escapes the bytes.
        (' M "backend/configs/runs/th\\341\\273\\255 nghi\\341\\273\\207m.yaml"', False),
        (' M "backend/evals/th\\341\\273\\255.py"', True),
    ],
)
def test_only_configs_may_be_dirty(line, blocks):
    assert blocks_run(line) is blocks
