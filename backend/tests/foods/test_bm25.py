import math

import pytest

from app.foods.bm25 import BM25, tokenize

# --- tokenize ---------------------------------------------------------------


def test_tokenize_folds_vietnamese_and_splits_punctuation():
    assert tokenize("Đậu phụ, chiên") == ["dau", "phu", "chien"]


def test_tokenize_keeps_digits_and_drops_empty_tokens():
    assert tokenize("Milk, 2% fat  (reduced)") == ["milk", "2", "fat", "reduced"]


# --- idf --------------------------------------------------------------------

CORPUS = [
    "Chicken, broilers or fryers, breast, meat only, raw",  # 0
    "Beef, ground, raw",  # 1
    "Pork, loin, raw",  # 2
    "Fish, salmon, raw",  # 3
    "Chicken, thigh, roasted",  # 4
]


def test_idf_matches_formula():
    bm = BM25(CORPUS)
    # "chicken" appears in 2 of 5 docs
    assert bm.idf("chicken") == pytest.approx(math.log(1 + (5 - 2 + 0.5) / (2 + 0.5)))


def test_rare_term_has_higher_idf_than_common_term():
    bm = BM25(CORPUS)
    assert bm.idf("breast") > bm.idf("raw")


def test_unknown_term_scores_nothing():
    bm = BM25(CORPUS)
    assert bm.score("tofu", 0) == 0.0


# --- score ------------------------------------------------------------------


def test_shorter_doc_wins_at_equal_tf():
    bm = BM25(["egg", "egg white yolk boiled hard large"])
    assert bm.score("egg", 0) > bm.score("egg", 1)


def test_tf_saturates():
    bm = BM25(["rice", "rice " * 10, "bread"], b=0.0)  # b=0 isolates the tf effect
    ratio = bm.score("rice", 1) / bm.score("rice", 0)
    assert 1 < ratio < 10


# --- search -----------------------------------------------------------------


def test_raw_chicken_breast_ranks_the_breast_first():
    bm = BM25(CORPUS)
    top = bm.search("raw chicken breast", k=5)
    assert top[0][0] == 0


def test_search_is_sorted_limited_and_skips_zero_scores():
    bm = BM25(CORPUS)
    top = bm.search("chicken", k=5)
    assert sorted(idx for idx, _ in top) == [0, 4]
    scores = [s for _, s in top]
    assert scores == sorted(scores, reverse=True)
    assert len(bm.search("raw", k=2)) == 2
