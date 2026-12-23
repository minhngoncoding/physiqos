import pytest

from app.foods.search import rrf

NOODLES, BAO, PHO = ("usda", "1"), ("usda", "2"), ("vn", "3")


def test_rrf_hand_computed_bun_example():
    bm25 = [BAO, ("x", "a"), ("x", "b"), NOODLES]  # noodles at rank 4
    vector = [("y", "a"), NOODLES]  # noodles at rank 2, bao absent
    fused = rrf([bm25, vector], k=60)
    scores = dict(fused)
    assert scores[NOODLES] == pytest.approx(1 / 64 + 1 / 62)
    assert scores[BAO] == pytest.approx(1 / 61)
    assert fused[0][0] == NOODLES  # in both lists beats rank 1 in one


def test_rrf_sorted_best_first_and_each_food_once():
    fused = rrf([[PHO, BAO], [BAO, PHO]])
    keys = [key for key, _ in fused]
    assert sorted(keys) == sorted([PHO, BAO])
    scores = [s for _, s in fused]
    assert scores == sorted(scores, reverse=True)


def test_rrf_empty_lists():
    assert rrf([[], []]) == []
