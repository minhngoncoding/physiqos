"""Embedding job: fill `foods.embedding` with bge-m3 vectors (#39, ISC-12).

Re-runnable like the ETL: it only touches foods with no vector, or a vector from another
model, and commits batch by batch, so a stopped run resumes where it left off.

Usage (from backend/, database up, Ollama running with bge-m3):
    uv run python -m app.foods.embed_foods
"""

import re
import time

import httpx
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.db import get_engine
from app.foods.embed import MODEL, embed
from app.foods.models import Food
from app.foods.sources import doc_text


def pending(session: Session, limit: int, skip: set[int] = frozenset()) -> list[Food]:
    """Up to `limit` foods that still need a vector from the current MODEL.
    `skip` holds ids that failed this run, so the loop does not retry them forever."""
    stmt = (
        select(Food)
        .where(
            or_(
                Food.embedding.is_(None),
                Food.embed_model.is_(None),
                Food.embed_model != MODEL,
            ),
            Food.id.not_in(skip),
        )
        .order_by(Food.id)
        .limit(limit)
    )
    return list(session.scalars(stmt))


def embed_one(text: str) -> list[float] | None:
    """Embed a single text. bge-m3 on Ollama (F16) returns NaN for a few texts; retry
    once with punctuation replaced by spaces, then give up (None)."""
    for attempt in (text, re.sub(r"[^\w\s]", " ", text)):
        try:
            return embed([attempt])[0]
        except httpx.HTTPStatusError:
            continue
    return None


def embed_batch(session: Session, foods: list[Food]) -> list[Food]:
    """Embed one batch with a single Ollama call, store the vectors, commit.
    If the batch call fails, embed one by one. Returns the foods that still failed."""
    texts = [doc_text({"name": f.name, "name_en": f.name_en}) for f in foods]
    try:
        vectors = embed(texts)
    except httpx.HTTPStatusError:
        vectors = [embed_one(t) for t in texts]
    failed = []
    for food, vector in zip(foods, vectors, strict=True):
        if vector is None:
            failed.append(food)
            continue
        food.embedding = vector
        food.embed_model = MODEL
    session.commit()  # per batch: a stopped run keeps what it finished
    return failed


BATCH = 64


def main() -> None:
    """Embed batches until nothing is pending; print progress and total time."""
    start = time.perf_counter()
    done = 0
    failed: list[Food] = []
    with Session(get_engine()) as session:
        while batch := pending(session, limit=BATCH, skip={f.id for f in failed}):
            failed += embed_batch(session, batch)
            done += len(batch)
            if done % (BATCH * 20) < BATCH:  # about every 1,280 foods
                print(f"{done} processed · {time.perf_counter() - start:.0f}s")
    print(f"done: {done} processed in {time.perf_counter() - start:.0f}s")
    print(f"failed (left NULL): {len(failed)}")
    for f in failed:
        print(f"  {f.id} {f.name!r}")


if __name__ == "__main__":
    main()
