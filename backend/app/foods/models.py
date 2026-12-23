"""The `foods` table: one row per food from USDA FoodData Central or the Vietnamese table.

Values are per 100 g (edible part for the Vietnamese table, see `waste_pct`).
`embedding` holds the bge-m3 vector of the food's name (#39); it stays NULL until the
embedding job runs, and `embed_model` records which model made it, since vectors from
different models cannot be compared.
"""

from pgvector.sqlalchemy import Vector
from sqlalchemy import Float, Index, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base


class Food(Base):
    __tablename__ = "foods"
    # (source, source_id) identifies a food in its database, so the ETL can upsert:
    # running it twice updates rows instead of duplicating them.
    __table_args__ = (
        UniqueConstraint("source", "source_id", name="uq_foods_source_id"),
        # HNSW index for cosine nearest-neighbour search on the embedding.
        Index(
            "ix_foods_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(
        String(32)
    )  # usda_sr_legacy | usda_foundation | usda_fndds | vn_fct
    source_id: Mapped[str] = mapped_column(String(32))  # USDA fdcId or VN "Mã số"
    name: Mapped[str] = mapped_column(Text)
    name_en: Mapped[str | None] = mapped_column(Text)  # VN table only
    kcal: Mapped[float | None] = mapped_column(Float)
    protein: Mapped[float | None] = mapped_column(Float)
    carb: Mapped[float | None] = mapped_column(Float)
    fat: Mapped[float | None] = mapped_column(Float)
    waste_pct: Mapped[float | None] = mapped_column(Float)
    portions: Mapped[list] = mapped_column(
        JSONB, default=list
    )  # [{"portion": "1 cup", "grams": 158}]
    embedding: Mapped[list[float] | None] = mapped_column(Vector(1024))  # bge-m3
    embed_model: Mapped[str | None] = mapped_column(String(64))  # e.g. "bge-m3"
