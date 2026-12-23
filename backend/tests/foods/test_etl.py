"""ETL tests. The upsert test needs the local database (docker compose up -d) and is skipped without it."""

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.exc import OperationalError

from app.core.db import get_engine
from app.foods import sources
from app.foods.etl import to_row, upsert
from app.foods.models import Food

VN_FOOD = {
    "fdc_id": "7017",
    "source": "vn_fct",
    "name": "Thịt lợn nạc",
    "name_en": "Pork, lean",
    "waste_pct": 2.0,
    "per_100g": {"calories": 139.0, "protein": 19.0, "carb": 0.0, "fat": 7.0},
    "portions": [],
}


def test_to_row_maps_parser_dict_to_columns():
    row = to_row(VN_FOOD)
    assert row == {
        "source": "vn_fct",
        "source_id": "7017",
        "name": "Thịt lợn nạc",
        "name_en": "Pork, lean",
        "kcal": 139.0,
        "protein": 19.0,
        "carb": 0.0,
        "fat": 7.0,
        "waste_pct": 2.0,
        "portions": [],
    }


def test_to_row_usda_food_has_no_name_en():
    usda = {"fdc_id": "168878", "source": "usda_sr_legacy", "name": "Rice, cooked",
            "per_100g": {"calories": 130, "protein": 2.69, "carb": 28.2, "fat": 0.28},
            "portions": [{"portion": "1.0 cup", "grams": 158}]}
    row = to_row(usda)
    assert row["name_en"] is None and row["waste_pct"] is None
    assert row["portions"] == [{"portion": "1.0 cup", "grams": 158}]


def test_vn_parser_strict_raises_without_pdftotext(monkeypatch, tmp_path):
    # The ETL must never load a table silently missing all 525 Vietnamese foods.
    monkeypatch.setattr(sources.shutil, "which", lambda _: None)
    with pytest.raises(RuntimeError, match="pdftotext"):
        sources.parse_vn_pdf(tmp_path / "x.pdf", strict=True)
    assert sources.parse_vn_pdf(tmp_path / "x.pdf") == []  # labeling mode only warns


@pytest.fixture
def engine():
    eng = get_engine()
    try:
        with eng.connect():
            pass
    except OperationalError:
        pytest.skip("local database not running (docker compose up -d)")
    yield eng
    with eng.begin() as conn:
        conn.execute(delete(Food).where(Food.source == "test"))


def test_upsert_twice_keeps_count_and_updates_values(engine):
    rows = [to_row({**VN_FOOD, "source": "test", "fdc_id": str(i)}) for i in range(3)]

    def n_test_rows():
        with engine.connect() as conn:
            return conn.execute(select(func.count()).where(Food.source == "test")).scalar_one()

    upsert(engine, rows)
    assert n_test_rows() == 3

    rows[0]["kcal"] = 999.0
    upsert(engine, rows)
    assert n_test_rows() == 3  # no duplicates on re-run
    with engine.connect() as conn:
        kcal = conn.execute(select(Food.kcal).where(Food.source == "test", Food.source_id == "0")).scalar_one()
    assert kcal == 999.0  # existing row updated
