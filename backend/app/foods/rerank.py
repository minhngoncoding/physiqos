"""Cross-encoder reranking (#39, ISC-12).

The retrievers embed query and food separately (fast, rough). The cross-encoder reads
each (query, food name) pair together and scores how well they match (slow, sharper),
so it only runs on the ~20 candidates hybrid search proposes.

Model: BAAI/bge-reranker-v2-m3 (multilingual, same family as bge-m3), on the GPU when
torch sees one. First run downloads the weights (~2 GB) from Hugging Face.

Demo:
    uv run python -m app.foods.rerank
"""

import json
from functools import cache

import httpx
from sentence_transformers import CrossEncoder

from app.foods.embed import OLLAMA_URL

MODEL = "BAAI/bge-reranker-v2-m3"
LLM_MODEL = "llama3.1"
LLM_PROMPT = """A user logged this food: "{query}"
Which candidate from a nutrition database is the same food, in the same form and
cooking state? Prefer the plain, common version; a different food that shares a word
(white bread for white rice) is wrong. Vietnamese and English names can both match.

Candidates:
{numbered}

Reply as JSON: {{"best": <candidate number>}}"""


def llm_pick[T](query: str, candidates: list[tuple[T, str]]) -> list[T]:
    """Ask the local LLM which candidate matches best; move it to the front and keep
    the rest in their original (fused) order. On a bad reply, keep the order as is."""
    items = [item for item, _ in candidates]
    numbered = "\n".join(f"{i}. {text}" for i, (_, text) in enumerate(candidates, 1))
    resp = httpx.post(
        f"{OLLAMA_URL}/api/generate",
        json={
            "model": LLM_MODEL,
            "prompt": LLM_PROMPT.format(query=query, numbered=numbered),
            "format": "json",
            "stream": False,
            "options": {"temperature": 0},
        },
        timeout=120,
    )
    resp.raise_for_status()
    try:
        best = int(json.loads(resp.json()["response"])["best"]) - 1
    except (ValueError, KeyError, TypeError):
        return items
    if not 0 <= best < len(items):
        return items
    return [items[best], *items[:best], *items[best + 1 :]]


@cache
def _model() -> CrossEncoder:
    """Load once per process; loading takes seconds, scoring 20 pairs takes ms."""
    return CrossEncoder(MODEL)


def rerank[T](
    query: str, candidates: list[tuple[T, str]], k: int = 5
) -> list[tuple[T, float]]:
    """Score each (query, text) pair and return the top k (item, score), best first.
    `candidates` pairs an item (e.g. a food key) with the text the model reads."""
    if not candidates:
        return []
    scores = _model().predict([(query, text) for _, text in candidates])
    ranked = sorted(zip((item for item, _ in candidates), scores), key=lambda p: -p[1])
    return [(item, float(score)) for item, score in ranked[:k]]


if __name__ == "__main__":
    import torch

    print(f"cuda available: {torch.cuda.is_available()}")
    query = "cơm trắng"
    names = [
        "Bread, white",
        "Rice, white, cooked, glutinous",
        "Rice, white, long-grain, regular, unenriched, cooked without salt",
        "Cốm",
        "Corn grain, white",
    ]
    for name, score in rerank(query, [(n, n) for n in names], k=5):
        print(f"{score:7.3f}  {name}")
