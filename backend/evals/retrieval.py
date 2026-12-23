"""Retrieval eval (ISC-12): recall@k of food search on food-name queries.

Queries live in `data/retrieval_v0.1.jsonl`: one short food name, as the decompose step
would emit it, with the one gold food (source, source_id) from the golden set label.
The corpus is read straight from the source files (same parsers as the ETL), so the eval
needs no database.

Usage (from backend/):
    uv run python -m evals.retrieval              # BM25, k=5, all splits
    uv run python -m evals.retrieval --split dev --k1 1.2 --b 0.75
"""

import argparse
import json
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path

from app.foods.bm25 import BM25
from app.foods.etl import DATA_DIR, read_all

QUERIES = DATA_DIR / "retrieval_v0.1.jsonl"
Key = tuple[str, str]  # (source, source_id)


def load_queries(path: Path = QUERIES, split: str | None = None) -> list[dict]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    return [r for r in rows if split is None or r["split"] == split]


def doc_text(food: dict) -> str:
    """What the retriever sees: the name, plus the English name the VN table carries."""
    return " ".join(filter(None, [food["name"], food.get("name_en")]))


def recall_at_k(
    queries: list[dict], search: Callable[[str], list[Key]], k: int
) -> tuple[float, list[dict]]:
    """Share of queries whose gold food is in the top k, and the misses."""
    misses = []
    for q in queries:
        accepted = {
            (g["source"], g["source_id"]) for g in [q["gold"], *q.get("also_ok", [])]
        }
        if not accepted & set(search(q["query"])[:k]):
            misses.append(q)
    return 1 - len(misses) / len(queries), misses


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["dev", "test"])
    ap.add_argument("--k", type=int, default=5)
    ap.add_argument("--k1", type=float, default=1.5)
    ap.add_argument("--b", type=float, default=0.75)
    args = ap.parse_args()

    foods = read_all()
    keys: list[Key] = [(f["source"], str(f["fdc_id"])) for f in foods]
    names = {key: f["name"] for key, f in zip(keys, foods)}
    bm = BM25([doc_text(f) for f in foods], k1=args.k1, b=args.b)

    def search(query: str) -> list[Key]:
        return [keys[i] for i, _ in bm.search(query, k=args.k)]

    queries = load_queries(split=args.split)
    missing = [
        q["id"]
        for q in queries
        if (q["gold"]["source"], q["gold"]["source_id"]) not in names
    ]
    if missing:
        raise SystemExit(f"gold foods not in corpus: {missing}")

    overall, misses = recall_at_k(queries, search, args.k)
    print(
        f"corpus {len(foods)} foods · queries {len(queries)} · k1={args.k1} b={args.b}"
    )
    print(f"recall@{args.k}: {overall:.1%}")
    by_lang = defaultdict(list)
    for q in queries:
        by_lang[q["lang"]].append(q)
    for lang, qs in sorted(by_lang.items()):
        r, _ = recall_at_k(qs, search, args.k)
        print(f"  {lang}: {r:.1%} ({len(qs)})")
    print(f"\nmisses ({len(misses)}):")
    for q in misses:
        gold = (q["gold"]["source"], q["gold"]["source_id"])
        top1 = search(q["query"])[:1]
        got = names[top1[0]] if top1 else "(no match)"
        print(f"  {q['id']} {q['query']!r} → want {names[gold]!r} · got {got!r}")


if __name__ == "__main__":
    main()
