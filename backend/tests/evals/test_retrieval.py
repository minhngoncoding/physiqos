from app.foods.sources import doc_text
from evals.retrieval import load_queries, recall_at_k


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


def test_doc_text_adds_english_name_when_present():
    assert doc_text({"name": "Trứng gà", "name_en": "Hen egg"}) == "Trứng gà Hen egg"
    assert doc_text({"name": "Honey", "name_en": None}) == "Honey"


def test_query_file_is_well_formed():
    rows = load_queries()
    ids = [r["id"] for r in rows]
    assert len(ids) == len(set(ids)) == 100
    assert {r["split"] for r in rows} == {"dev", "test"}
    assert all(r["query"].strip() and r["gold"]["source_id"] for r in rows)
