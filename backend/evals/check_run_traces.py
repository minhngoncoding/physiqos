"""ISC-8: every model call of an eval run reached Langfuse.

Run from backend/:
    uv run --env-file .env python -m evals.check_run_traces <run_id>
"""

import json
import sys

from langfuse import get_client

from evals.config import REPO_ROOT

RUNS_DIR = REPO_ROOT / "runs"


def load_trace_ids(run_id: str) -> set[str]:
    """Step 1: trace_id of every line in runs/<run_id>/predictions.jsonl."""
    path = RUNS_DIR / run_id / "predictions.jsonl"
    if not path.exists():
        raise SystemExit(f"no predictions for run {run_id}: {path}")

    trace_ids: set[str] = set()
    missing: list[str] = []  # sample_ids whose line has no trace_id
    with path.open() as f:
        for line in f:
            if not line.strip():
                continue
            row = json.loads(line)
            trace_id = row.get("trace_id")
            if trace_id:
                trace_ids.add(trace_id)
            else:
                missing.append(row.get("sample_id", "?"))

    # A line without a trace_id is a model call we can never find on Langfuse: fail now, name the samples.
    if missing:
        raise SystemExit(
            f"{len(missing)} prediction(s) have no trace_id: {', '.join(missing)}"
        )
    return trace_ids


def fetch_generations(run_id: str) -> dict[str, int]:
    """Step 2: {trace_id: số generation}, lọc theo session_id = run_id, đi hết các trang."""
    langfuse = get_client()
    if not langfuse.auth_check():
        raise SystemExit("Langfuse auth failed: check keys and LANGFUSE_BASE_URL")

    counts: dict[str, int] = {}
    # Observation ids, so a row repeated across pages is counted once.
    seen: set[str] = set()
    cursor: str | None = None
    while True:
        page = langfuse.api.observations.get_many(
            session_id=run_id, type="GENERATION", limit=100, cursor=cursor
        )
        for obs in page.data:
            if obs.id in seen:
                continue
            seen.add(obs.id)
            counts[obs.trace_id] = counts.get(obs.trace_id, 0) + 1
        # A page may be short or even empty while more remain: stop only when there is no next cursor.
        cursor = page.meta.cursor
        if not cursor:
            return counts


def compare(expected: set[str], found: dict[str, int]) -> list[str]:
    """Step 3: thiếu generation, 2+ generation, trace lạ."""
    problems: list[str] = []
    for trace_id in sorted(expected - found.keys()):
        problems.append(f"missing: trace {trace_id} has no generation on Langfuse")
    for trace_id, n in sorted(found.items()):
        if trace_id in expected and n > 1:
            problems.append(
                f"duplicate: trace {trace_id} has {n} generations (expected 1)"
            )
    for trace_id in sorted(found.keys() - expected):
        problems.append(
            f"stray: trace {trace_id} is in the run's session but not in predictions.jsonl"
        )
    return problems


def main() -> None:
    """Step 4: in lỗi, exit 1 nếu có."""
    if len(sys.argv) != 2:
        raise SystemExit("usage: python -m evals.check_run_traces <run_id>")
    run_id = sys.argv[1]

    expected = load_trace_ids(run_id)
    found = fetch_generations(run_id)
    problems = compare(expected, found)

    for p in problems:
        print(p)
    print(
        f"run {run_id}: {len(expected)} predictions, {sum(found.values())} generations "
        f"on {len(found)} traces, {len(problems)} problem(s)"
    )
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
