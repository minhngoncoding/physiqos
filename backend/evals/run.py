"""Run one eval: config -> predictor -> samples -> runs/<id>/.

Usage (from backend/):
    uv run --env-file .env python -m evals.run configs/baseline_text.yaml
"""

import json
import sys
from pathlib import Path

import yaml

from evals.config import REPO_ROOT, RunConfig, load_config, resolve
from evals.llm.anthropic_client import AnthropicClient
from evals.llm.base import LLMClient, LLMResponse
from evals.predictors.base import Predictor
from evals.predictors.zero_shot_text import ZeroShotTextPredictor

# Registry: the only place that lists valid predictor names.
PREDICTORS: dict[str, type[Predictor]] = {
    "zero_shot_text": ZeroShotTextPredictor,
}

RUNS_DIR = REPO_ROOT / "runs"  # gitignored

# TODO(3c): replace with the real run id (hash of config + inputs + git sha).
TEMP_RUN_ID = "dev-test"


def build_predictor(config: RunConfig, client: LLMClient) -> Predictor:
    # Guard clause: a wrong name stops the run before any file is read or any
    # API call is made.
    if config.predictor not in PREDICTORS:
        raise ValueError(
            f"Unknown predictor {config.predictor!r}. Valid: {sorted(PREDICTORS)}"
        )
    predictor_cls = PREDICTORS[config.predictor]  # the class
    return predictor_cls(client, resolve(config.prompt_path))  # an instance


def load_samples(path: Path, split: str, max_samples: int | None) -> list[dict]:
    """First `max_samples` samples of `split`, in file order (deterministic)."""
    with path.open(encoding="utf-8") as f:
        samples = [json.loads(line) for line in f if line.strip()]
    selected = [s for s in samples if s["split"] == split]
    return selected[:max_samples]  # [:None] keeps the whole list


def status_l1(error: str | None) -> str:
    """Map the client's free-text error to one of the 5 codes in README §5."""
    if error is None:
        return "ok"
    if error.startswith("refusal"):
        return "refusal"
    if error.startswith("max_tokens"):
        return "max_tokens"
    if error.startswith("APITimeoutError"):
        return "timeout"
    return "api_error"


def to_line(sample: dict, response: LLMResponse) -> dict:
    """One line of predictions.jsonl: everything only a model call can give."""
    l1 = status_l1(response.error)
    if l1 != "ok":
        l2 = None  # layer 2 never ran
    elif response.parse_error is None:
        l2 = "ok"
    else:
        l2 = "validation_error"
    return {
        "sample_id": sample["id"],
        # Layer 1: the API call
        "status_l1": l1,
        "error_detail": response.error,
        "attempts": 1,  # no retry yet (P1)
        "input_tokens": response.input_tokens,
        "output_tokens": response.output_tokens,
        "latency_ms": round(response.latency_ms, 1),
        # Layer 2: the content
        "text": response.text,
        # Dump `parsed` on its own: dumping the whole response may give {}.
        "parsed": response.parsed.model_dump() if response.parsed else None,
        "status_l2": l2,
        "first_attempt_ok": l2 == "ok",  # only one attempt for now
        "trace_id": None,  # Langfuse, W1 Thu
    }


def main(config_path: str) -> None:
    config = load_config(config_path)
    # The only place that knows which provider we call. The client is injected
    # into the predictor, so tests can pass a fake one.
    client = AnthropicClient(config)
    predictor = build_predictor(config, client)
    samples = load_samples(
        resolve(config.dataset_path), config.split, config.max_samples
    )

    run_dir = RUNS_DIR / TEMP_RUN_ID
    run_dir.mkdir(parents=True, exist_ok=True)
    # mode="json" turns Path into str, so YAML can write it.
    (run_dir / "config.yaml").write_text(
        yaml.safe_dump(config.model_dump(mode="json"), sort_keys=False),
        encoding="utf-8",
    )

    print(
        f"run {TEMP_RUN_ID}: {config.predictor} on {len(samples)} {config.split} samples"
    )
    # "w" = start a fresh file (3c will refuse to reuse a run dir instead).
    with (run_dir / "predictions.jsonl").open("w", encoding="utf-8") as f:
        for i, sample in enumerate(samples, start=1):
            response = predictor.predict(sample)
            line = to_line(sample, response)
            # Write each line as soon as it is ready: a crash at sample 40
            # keeps the first 39.
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
            f.flush()
            print(
                f"[{i}/{len(samples)}] {sample['id']} "
                f"l1={line['status_l1']} l2={line['status_l2']} "
                f"{line['latency_ms']:.0f} ms"
            )
    print(f"→ {run_dir}")


if __name__ == "__main__":
    main(sys.argv[1])
