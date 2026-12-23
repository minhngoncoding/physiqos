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
from app.foods.rerank import llm_pick, rerank
from app.foods.rewrite import rewrite
from app.foods.search import rrf, vector_search
from app.foods.sources import doc_text

QUERIES = DATA_DIR / "retrieval_v0.1.jsonl"
Key = tuple[str, str]  # (source, source_id)


def load_queries(path: Path = QUERIES, split: str | None = None) -> list[dict]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    return [r for r in rows if split is None or r["split"] == split]


NUTRIENTS = ("calories", "protein", "carb", "fat")


def nutrition_match(
    gold: dict, got: dict, rel: float = 0.15, floor_g: float = 2.0
) -> bool:
    """True when `got` (per 100 g) would give the same nutrition as `gold`: kcal within
    15%, and each macro within 15% or within 2 g (so 0 g vs 0.5 g still matches).
    A missing value never matches."""
    for n in NUTRIENTS:
        g, x = gold.get(n), got.get(n)
        if g is None or x is None:
            return False
        diff = abs(x - g)
        if diff <= rel * abs(g):
            continue
        if n != "calories" and diff <= floor_g:
            continue
        return False
    return True


def nutrition_at_k(
    queries: list[dict],
    search: Callable[[str], list[Key]],
    k: int,
    per_100g: dict[Key, dict],
) -> float:
    """Share of queries where some top-k food matches the gold food's nutrition."""
    hits = 0
    for q in queries:
        gold = per_100g[(q["gold"]["source"], q["gold"]["source_id"])]
        if any(nutrition_match(gold, per_100g[key]) for key in search(q["query"])[:k]):
            hits += 1
    return hits / len(queries)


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
    ap.add_argument(
        "--rerank",
        choices=["none", "query", "rewrite", "llm"],
        default="none",
        help="hybrid: rerank the top `pool` fused candidates with the cross-encoder, "
        "reading the original query or the rewrite",
    )
    args = ap.parse_args()

    foods = read_all()
    keys: list[Key] = [(f["source"], str(f["fdc_id"])) for f in foods]
    names = {key: f["name"] for key, f in zip(keys, foods)}
    texts = {key: doc_text(f) for key, f in zip(keys, foods)}
    per_100g = {key: f["per_100g"] for key, f in zip(keys, foods)}
    rewritten = cache(rewrite)  # one LLM call per query, reused by search and rerank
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
        variants = [query, rewritten(query)] if args.rewrite else [query]
        lists = [top(v, args.pool) for v in variants for top in (bm25_top, vector_top)]
        fused = [key for key, _ in rrf(lists)]
        if args.rerank == "none":
            return fused[: args.k]
        pool = [(key, texts[key]) for key in fused[: args.pool]]
        if args.rerank == "llm":  # LLM picks the best; the rest keep fused order
            return llm_pick(query, pool)[: args.k]
        reader = query if args.rerank == "query" else rewritten(query)
        return [key for key, _ in rerank(reader, pool, k=args.k)]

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
        + (", rewrite=llama3.1" if args.rewrite else "")
        + (f", rerank={args.rerank}" if args.rerank != "none" else ""),
    }[args.retriever]
    print(
        f"{args.retriever} · corpus {len(foods)} foods · queries {len(queries)} · {params}"
    )
    print(f"recall@{args.k}: {overall:.1%}")
    # recall@1 from the same ranked lists: the food the pipeline would actually use
    print(f"recall@1: {recall_at_k(queries, search, 1)[0]:.1%}")
    # nutrition@1: the top food gives the gold food's kcal and macros (15% / 2 g)
    print(f"nutrition@1: {nutrition_at_k(queries, search, 1, per_100g):.1%}")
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
