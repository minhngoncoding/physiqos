"""Text → vector with bge-m3 via the local Ollama server (#39, ISC-12).

Used twice: once to embed every food name into pgvector, and on every search to embed
the query. Both must use the same model, or the vectors are not comparable.

Demo (Ollama running, `ollama pull bge-m3` done):
    uv run python -m app.foods.embed
"""

import math
import os

import httpx

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
MODEL = "bge-m3"  # multilingual (vi + en), 1024 dimensions


def embed(texts: list[str]) -> list[list[float]]:
    """One vector per text, in the same order. One HTTP call for the whole batch."""
    resp = httpx.post(
        f"{OLLAMA_URL}/api/embed",
        json={"model": MODEL, "input": texts},
        timeout=120,
    )
    resp.raise_for_status()
    return resp.json()["embeddings"]


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    return dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


if __name__ == "__main__":
    query = "cơm trắng"
    foods = ["Rice, white, long-grain, regular, cooked", "Cốm", "Thịt lợn nạc"]
    q, *vs = embed([query, *foods])
    print(f"vector length: {len(q)}")
    for name, v in zip(foods, vs):
        print(f"{cosine(q, v):.3f}  {query!r} vs {name!r}")
