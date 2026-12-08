"""Run one eval: config -> predictor -> samples -> runs/<id>/.

Usage (from backend/):
    uv run --env-file .env python -m evals.run configs/runs/baseline_text.yaml
"""

import json
import sys
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from pathlib import Path

import yaml

from evals.config import REPO_ROOT, RunConfig, load_config, resolve
from evals.llm.anthropic_client import AnthropicClient
from evals.llm.base import LLMClient, LLMResponse
from evals.predictors.base import Predictor
from evals.predictors.zero_shot_image import ZeroShotImagePredictor, check_image
from evals.predictors.zero_shot_text import ZeroShotTextPredictor
from evals.pricing import Prices, cost_usd, load_prices
from evals.run_id import compute_run_id, dirty_files, file_hash, git_sha
from langfuse import get_client
from evals.tracing import TracedClient, init_tracing, sample_trace

# Registry: the only place that lists valid predictor names.
PREDICTORS: dict[str, type[Predictor]] = {
    "zero_shot_text": ZeroShotTextPredictor,
    "zero_shot_image": ZeroShotImagePredictor,
}

RUNS_DIR = REPO_ROOT / "runs"  # gitignored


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


def trace_input(sample: dict) -> str | list[str]:
    """What the trace shows as input: the text, or the image paths.

    Never the image bytes or base64, the path is enough
    to find the file, and keeps traces small.
    """
    if "input" in sample:
        return sample["input"]
    return [image["path"] for image in sample["images"]]


@dataclass
class RunResult:
    n_done: int
    cost_usd: float
    stop_reason: str | None  # None = every sample ran; "max_cost_usd" = cap hit


def no_trace(sample: dict) -> AbstractContextManager:
    return nullcontext()  # yields None: no span


def run_samples(
    predictor: Predictor,
    samples: list[dict],
    out_path: Path,
    *,
    model: str,
    prices: Prices,
    max_cost_usd: float | None,
    trace: Callable[[dict], AbstractContextManager] = no_trace,
) -> RunResult:
    """Run the samples in order, one line per sample in `out_path`.

    The cap is checked after each sample, so a run can go over it by at most
    the cost of one sample. Failed calls still count: their tokens are billed.
    """
    price = prices[model]  # main() checked that the model is in the table
    total = 0.0
    n_done = 0
    with out_path.open("w", encoding="utf-8") as f:
        for i, sample in enumerate(samples, start=1):
            with trace(sample) as span:
                if span is not None:
                    span.update(input=trace_input(sample))
                response = predictor.predict(sample)
                line = to_line(sample, response)
                if span is not None:
                    line["trace_id"] = span.trace_id
                    span.update(output=line["parsed"])
            # A crash at sample 40 keeps the first 39.
            f.write(json.dumps(line, ensure_ascii=False) + "\n")
            f.flush()
            n_done += 1
            total += cost_usd(response, price)
            print(
                f"[{i}/{len(samples)}] {sample['id']} "
                f"l1={line['status_l1']} l2={line['status_l2']} "
                f"{line['latency_ms']:.0f} ms ${total:.3f}"
            )
            if max_cost_usd is not None and total > max_cost_usd:
                print(f"Stopped: ${total:.3f} > max_cost_usd ${max_cost_usd}")
                return RunResult(n_done, total, "max_cost_usd")
    return RunResult(n_done, total, None)


STATUS_FILE = "status.json"


def write_status(run_dir: Path, result: RunResult, n_expected: int) -> None:
    """Written only when the sample loop returns: no file = crashed or killed."""
    status = {
        "complete": result.stop_reason is None and result.n_done == n_expected,
        "n_done": result.n_done,
        "n_expected": n_expected,
        "stop_reason": result.stop_reason,
        "cost_usd": round(result.cost_usd, 4),
    }
    (run_dir / STATUS_FILE).write_text(json.dumps(status, indent=2), encoding="utf-8")


def read_status(run_dir: Path) -> dict | None:
    path = run_dir / STATUS_FILE
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def main(config_path: str) -> None:
    config = load_config(config_path)

    # 1. Refuse a dirty tree: git_sha must describe the code that runs.
    dirty = dirty_files()
    if dirty:
        sys.exit(
            "Refusing to run: uncommitted changes (commit or stash them first):\n"
            + "\n".join(f"  {line}" for line in dirty)
        )

    # 2. Run id from content: config + prompt file + dataset file + commit.
    pinned = {
        "prompt_hash": file_hash(resolve(config.prompt_path)),
        "dataset_hash": file_hash(resolve(config.dataset_path)),
        "git_sha": git_sha(),
    }
    run_id = compute_run_id(config, **pinned)
    run_dir = RUNS_DIR / run_id

    # 3. Same id = same run: point to it instead of paying for it again.
    # Only a complete run counts. A stopped one (cost cap, crash, Ctrl-C) has
    # the same id (max_cost_usd is not in it), so it must not pass for done.
    if run_dir.exists():
        status = read_status(run_dir)
        if status and status["complete"]:
            print(f"Run {run_id} already exists: {run_dir}")
            print("Nothing to do. Delete that folder to run it again.")
            return
        why = (
            f"stopped: {status['stop_reason']}, {status['n_done']}/{status['n_expected']} samples"
            if status
            else "no status.json: it crashed or was interrupted"
        )
        sys.exit(f"Run {run_id} exists but is incomplete ({why}).\nDelete {run_dir} to run it again.")

    # 4. Build everything that can fail on a typo before creating the folder.
    # The only place that knows which provider we call. The client is injected
    # into the predictor, so tests can pass a fake one.
    init_tracing()  # before TracedClient: it calls get_client()
    client = TracedClient(AnthropicClient(config), model=config.model)
    predictor = build_predictor(config, client)
    samples = load_samples(
        resolve(config.dataset_path), config.split, config.max_samples
    )
    # Every image must be the labeled file, checked before any API call.
    for sample in samples:
        for image in sample.get("images", []):
            check_image(image)
    prices = load_prices()
    if config.model not in prices:
        sys.exit(f"No price for {config.model!r} in pricing.yaml: add it first.")

    try:
        # 5. Record the run: the config as written + what the id was computed from.
        run_dir.mkdir(parents=True)
        record = {
            **config.model_dump(mode="json"),  # mode="json": Path -> str for YAML
            "pinned": {"run_id": run_id, **pinned},
        }
        (run_dir / "config.yaml").write_text(
            yaml.safe_dump(record, sort_keys=False), encoding="utf-8"
        )

        # 6. One line per sample, written as soon as it is ready.
        print(
            f"run {run_id}: {config.predictor} on {len(samples)} {config.split} samples"
        )
        result = run_samples(
            predictor,
            samples,
            run_dir / "predictions.jsonl",
            model=config.model,
            prices=prices,
            max_cost_usd=config.max_cost_usd,
            trace=lambda sample: sample_trace(
                run_id, sample["id"], pinned["prompt_hash"]
            ),
        )
        write_status(run_dir, result, len(samples))
        print(f"{result.n_done}/{len(samples)} samples, ${result.cost_usd:.3f}")
        if result.stop_reason:
            print(f"INCOMPLETE: stopped by {result.stop_reason}. Delete the folder to re-run.")
        print(f"→ {run_dir}")
    finally:
        get_client().flush()


if __name__ == "__main__":
    main(sys.argv[1])
