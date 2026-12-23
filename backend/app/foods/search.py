"""Food search over the `foods` table (#39, ISC-12).

vector_search: embed the query with bge-m3, then let Postgres order foods by cosine
distance (`<=>`), which the HNSW index `ix_foods_embedding_hnsw` serves.

Demo (database up, Ollama running):
    uv run python -m app.foods.search "cơm trắng"
"""

import sys
from collections import defaultdict

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.foods.embed import embed
from app.foods.models import Food

Key = tuple[str, str]  # (source, source_id)


def vector_search(session: Session, query: str, k: int = 5) -> list[tuple[Key, float]]:
    """Top-k foods by cosine distance to the query (0 = same direction), closest first.
    Returns [] when bge-m3 yields NaN for this query (see embed_foods.embed_one), so
    hybrid search falls back to BM25 instead of crashing; other errors still raise."""
    try:
        q = embed([query])[0]
    except httpx.HTTPStatusError as e:
        if "NaN" in e.response.text:
            return []
        raise
    distance = Food.embedding.cosine_distance(q)  # SQL: embedding <=> :q
    stmt = (
        select(Food.source, Food.source_id, distance)
        .where(Food.embedding.is_not(None))
        .order_by(distance)
        .limit(k)
    )
    return [((src, sid), dist) for src, sid, dist in session.execute(stmt)]


def rrf(rankings: list[list[Key]], k: int = 60) -> list[tuple[Key, float]]:
    """Reciprocal rank fusion: score(food) = sum over lists of 1 / (k + rank), rank from 1.
    Uses ranks only, so BM25 scores and cosine distances never need a common scale."""
    scores: dict[Key, float] = defaultdict(float)
    for ranking in rankings:
        for rank, key in enumerate(ranking, start=1):
            scores[key] += 1 / (k + rank)
    return sorted(scores.items(), key=lambda kv: kv[1], reverse=True)


if __name__ == "__main__":
    from app.core.db import get_engine

    query = sys.argv[1] if len(sys.argv) > 1 else "cơm trắng"
    with Session(get_engine()) as session:
        for (src, sid), dist in vector_search(session, query):
            name = session.scalar(
                select(Food.name).where(Food.source == src, Food.source_id == sid)
            )
            print(f"{dist:.3f}  {src}:{sid}  {name}")
