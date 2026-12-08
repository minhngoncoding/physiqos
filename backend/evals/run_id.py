"""Reproducibility: the run id and the git checks it depends on (README §1).

run_id = sha256(model, effort, max_tokens, predictor, prompt_hash,
                dataset_hash, split, max_samples, git_sha)[:8]
"""

import hashlib
import json
import subprocess
from pathlib import Path

from evals.config import REPO_ROOT, RunConfig


def file_hash(path: Path) -> str:
    """Hash a file by content, never by name (text_v0.1.jsonl holds v0.1.1)."""
    return hashlib.sha256(path.read_bytes()).hexdigest()[:8]


def _git(*args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=REPO_ROOT, capture_output=True, text=True, check=True
    )
    return result.stdout.strip()


def git_sha() -> str:
    return _git("rev-parse", "HEAD")


# Uncommitted changes here do not block a run: a run config is already
# recorded in full (its fields in the run id, the whole file copied to
# runs/<id>/config.yaml), and pricing.yaml only decides when a run stops.
# Prompts and data still block: they are project assets that need git history.
NOT_BLOCKING_PREFIX = "backend/configs/"


def blocks_run(status_line: str) -> bool:
    """True if one `git status --porcelain` line must stop the runner."""
    # "XY path". Split on whitespace, not a fixed column: _git() strips the
    # output, so the first line may have lost its leading space (" M" -> "M").
    path = status_line.split(maxsplit=1)[1]
    # Rename: "old -> new", both sides must be allowed. Git puts quotes around a
    # path with spaces or non-ASCII characters ("thử nghiệm.yaml"); strip them.
    paths = [p.strip('"') for p in path.split(" -> ")]
    return any(not p.startswith(NOT_BLOCKING_PREFIX) for p in paths)


def dirty_files() -> list[str]:
    """Uncommitted changes that stop a run. Not empty = git_sha does not
    describe the code."""
    out = _git("status", "--porcelain")
    return [line for line in out.splitlines() if blocks_run(line)] if out else []


def compute_run_id(
    config: RunConfig, prompt_hash: str, dataset_hash: str, git_sha: str
) -> str:
    # Only what can change the output goes in. Paths are left out on purpose:
    # the file *content* is in via the two hashes. max_cost_usd is left out too:
    # a cap changes when a run stops, not what any prediction is.
    payload = {
        "model": config.model,
        "effort": config.effort,
        "max_tokens": config.max_tokens,
        "predictor": config.predictor,
        "prompt_hash": prompt_hash,
        "dataset_hash": dataset_hash,
        "split": config.split,
        "max_samples": config.max_samples,
        "git_sha": git_sha,
    }
    # sort_keys: the same dict always gives the same string, so the same hash.
    text = json.dumps(payload, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]
