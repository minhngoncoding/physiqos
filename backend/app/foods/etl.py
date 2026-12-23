"""ETL: load USDA FoodData Central and the Vietnamese food table into the `foods` table.

Re-runnable (ISC-11): rows are upserted on (source, source_id), so running it twice
updates rows instead of duplicating them, and the row count stays the same.

Usage (from backend/, database up via `docker compose up -d`, schema via `alembic upgrade head`):
    uv run python -m app.foods.etl
"""

import json
import sys
from collections import Counter
from collections.abc import Iterable
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Engine

from app.core.db import get_engine
from app.foods.models import Food
from app.foods.sources import extract, parse_vn_pdf

DATA_DIR = Path(__file__).resolve().parents[3] / "data"  # repo_root/data
EXPECTED_SOURCES = {"usda_foundation", "usda_sr_legacy", "usda_fndds", "vn_fct"}
BATCH = 1000


def read_all(data_dir: Path = DATA_DIR) -> list[dict]:
    """Every food from the three FDC JSON files and the VN PDF, as parser dicts."""
    foods = []
    for path in sorted(data_dir.glob("FoodData_Central_*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        for records in data.values():  # top-level key differs per download
            foods.extend(extract(food) for food in records)
    foods.extend(
        parse_vn_pdf(data_dir / "raw" / "vn_fct" / "VTN_FCT_2007.pdf", strict=True)
    )
    return foods


def to_row(food: dict) -> dict:
    """Parser dict -> one `foods` row (column names of app.foods.models.Food)."""
    n = food["per_100g"]
    return {
        "source": food["source"],
        "source_id": food["fdc_id"],
        "name": food["name"],
        "name_en": food.get("name_en"),
        "kcal": n["calories"],
        "protein": n["protein"],
        "carb": n["carb"],
        "fat": n["fat"],
        "waste_pct": food.get("waste_pct"),
        "portions": food["portions"],
    }


def upsert(engine: Engine, rows: Iterable[dict]) -> int:
    """Insert rows, or update them when (source, source_id) already exists. Returns rows sent."""
    # One statement may not touch the same key twice, so keep the last row per key.
    unique = list({(r["source"], r["source_id"]): r for r in rows}.values())
    with engine.begin() as conn:  # one transaction: all rows or none
        for i in range(0, len(unique), BATCH):
            stmt = insert(Food).values(unique[i : i + BATCH])
            updated = {
                c: stmt.excluded[c]
                for c in unique[0]
                if c not in ("source", "source_id")
            }
            conn.execute(
                stmt.on_conflict_do_update(
                    constraint="uq_foods_source_id", set_=updated
                )
            )
    return len(unique)


def counts(engine: Engine) -> dict[str, int]:
    with engine.connect() as conn:
        return dict(
            conn.execute(select(Food.source, func.count()).group_by(Food.source)).all()
        )


def main() -> None:
    rows = [to_row(f) for f in read_all()]
    per_source = Counter(r["source"] for r in rows)
    missing = EXPECTED_SOURCES - set(per_source)
    if missing:
        sys.exit(
            f"no rows parsed for {sorted(missing)}: refusing to load a partial table"
        )

    engine = get_engine()
    before = counts(engine)
    sent = upsert(engine, rows)
    after = counts(engine)
    print(f"parsed {len(rows)} rows, upserted {sent}")
    for source in sorted(after):
        print(f"  {source:<16} {before.get(source, 0):>6} -> {after[source]:>6}")


if __name__ == "__main__":
    main()
