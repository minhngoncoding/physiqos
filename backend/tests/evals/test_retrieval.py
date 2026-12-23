from app.foods.sources import doc_text
from evals.retrieval import load_queries, nutrition_match, recall_at_k


def q(id_, query, source, source_id):
    return {
        "id": id_,
        "query": query,
        "gold": {"source": source, "source_id": source_id},
    }


def test_recall_at_k_counts_gold_within_k_only():
    queries = [q("a", "rice", "s", "1"), q("b", "egg", "s", "2")]
    results = {"rice": [("s", "1"), ("s", "9")], "egg": [("s", "9"), ("s", "2")]}
    r1, misses1 = recall_at_k(queries, results.__getitem__, k=1)
    r2, misses2 = recall_at_k(queries, results.__getitem__, k=2)
    assert r1 == 0.5 and [m["id"] for m in misses1] == ["b"]
    assert r2 == 1.0 and misses2 == []


def test_also_ok_counts_as_a_hit():
    query = q("a", "sugar", "s", "1") | {
        "also_ok": [{"source": "vn", "source_id": "7"}]
    }
    r, misses = recall_at_k([query], lambda _: [("vn", "7")], k=5)
    assert r == 1.0 and misses == []


RICE = {"calories": 130, "protein": 2.7, "carb": 28.2, "fat": 0.3}


def test_nutrition_match_accepts_near_identical_rice():
    other = {"calories": 130, "protein": 2.4, "carb": 28.6, "fat": 0.2}
    assert nutrition_match(RICE, other)


def test_nutrition_match_rejects_kcal_over_15_percent():
    sticky = {"calories": 97, "protein": 2.0, "carb": 21.1, "fat": 0.2}
    assert not nutrition_match(RICE, sticky)  # 97 vs 130 is 25% off


def test_nutrition_match_uses_2g_floor_for_small_macros():
    # fat 0.3 vs 1.9: 533% off but only 1.6 g, within the 2 g floor
    assert nutrition_match(RICE, RICE | {"fat": 1.9})
    assert not nutrition_match(RICE, RICE | {"fat": 2.5})  # 2.2 g and >15%


def test_nutrition_match_same_kcal_wrong_macros_fails():
    # same kcal, protein and carb swapped around: Ngôn's case
    assert not nutrition_match(RICE, RICE | {"protein": 20.0, "carb": 10.0})


def test_nutrition_match_missing_value_fails():
    assert not nutrition_match(RICE, RICE | {"calories": None})


def test_doc_text_adds_english_name_when_present():
    assert doc_text({"name": "Trứng gà", "name_en": "Hen egg"}) == "Trứng gà Hen egg"
    assert doc_text({"name": "Honey", "name_en": None}) == "Honey"


def test_query_file_is_well_formed():
    rows = load_queries()
    ids = [r["id"] for r in rows]
    assert len(ids) == len(set(ids)) == 100
    assert {r["split"] for r in rows} == {"dev", "test"}
    assert all(r["query"].strip() and r["gold"]["source_id"] for r in rows)
