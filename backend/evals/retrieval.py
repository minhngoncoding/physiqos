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
from functools import cache
from pathlib import Path

from sqlalchemy.orm import Session

from app.core.db import get_engine
from app.foods.bm25 import BM25
from app.foods.etl import DATA_DIR, read_all
from app.foods.rewrite import rewrite
from app.foods.search import rrf, vector_search
from app.foods.sources import doc_text

QUERIES = DATA_DIR / "retrieval_v0.1.jsonl"
Key = tuple[str, str]  # (source, source_id)


def load_queries(path: Path = QUERIES, split: str | None = None) -> list[dict]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    return [r for r in rows if split is None or r["split"] == split]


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
    ap.add_argument("--retriever", choices=["bm25", "vector", "hybrid"], default="bm25")
    ap.add_argument("--pool", type=int, default=20, help="hybrid: candidates per list")
    ap.add_argument(
        "--rewrite",
        action="store_true",
        help="hybrid: also search an LLM-rewritten English name, fuse all lists",
    )
    args = ap.parse_args()

    foods = read_all()
    keys: list[Key] = [(f["source"], str(f["fdc_id"])) for f in foods]
    names = {key: f["name"] for key, f in zip(keys, foods)}
    bm = BM25([doc_text(f) for f in foods], k1=args.k1, b=args.b)
    session = Session(get_engine())  # vector/hybrid: DB embeddings + Ollama

    def bm25_top(query: str, n: int) -> list[Key]:
        return [keys[i] for i, _ in bm.search(query, k=n)]

    def vector_top(query: str, n: int) -> list[Key]:
        return [key for key, _ in vector_search(session, query, k=n)]

    def run(query: str) -> list[Key]:
        if args.retriever == "bm25":
            return bm25_top(query, args.k)
        if args.retriever == "vector":
            return vector_top(query, args.k)
        # hybrid: each retriever proposes `pool` candidates, RRF picks the final k
        variants = [query, rewrite(query)] if args.rewrite else [query]
        lists = [top(v, args.pool) for v in variants for top in (bm25_top, vector_top)]
        return [key for key, _ in rrf(lists)][: args.k]

    @cache  # each query is searched once even though the report asks several times
    def search(query: str) -> list[Key]:
        return run(query)

    queries = load_queries(split=args.split)
    missing = [
        q["id"]
        for q in queries
        if (q["gold"]["source"], q["gold"]["source_id"]) not in names
    ]
    if missing:
        raise SystemExit(f"gold foods not in corpus: {missing}")

    overall, misses = recall_at_k(queries, search, args.k)
    params = {
        "bm25": f"k1={args.k1} b={args.b}",
        "vector": "bge-m3",
        "hybrid": f"bm25 + bge-m3, rrf k=60, pool={args.pool}"
        + (", rewrite=llama3.1" if args.rewrite else ""),
    }[args.retriever]
    print(
        f"{args.retriever} · corpus {len(foods)} foods · queries {len(queries)} · {params}"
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
