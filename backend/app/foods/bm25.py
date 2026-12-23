"""BM25 lexical search over food names (#39, ISC-12). Written by hand, no library.

Scoring (Okapi BM25, Lucene's IDF variant, which never goes negative):

    idf(t)      = ln(1 + (N - n_t + 0.5) / (n_t + 0.5))
    score(q, d) = sum over t in q of
                  idf(t) * tf(t, d) * (k1 + 1)
                  / (tf(t, d) + k1 * (1 - b + b * |d| / avgdl))

N = number of documents, n_t = documents containing t, tf(t, d) = count of t in d,
|d| = tokens in d, avgdl = mean tokens per document.

Run the tests: `uv run pytest tests/foods/test_bm25.py -q`
"""

import heapq
import math
import re
from collections import Counter

from app.foods.sources import fold  # "Đậu phụ" -> "dau phu" (lowercase, no diacritics)

TOKEN = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    """Fold diacritics and case, then split on anything that is not a letter or digit."""
    return TOKEN.findall(fold(text))


class BM25:
    def __init__(self, docs: list[str], k1: float = 1.5, b: float = 0.75):
        """Index `docs` once; precompute everything `score` needs."""
        self.k1, self.b = k1, b
        tokens = [tokenize(d) for d in docs]
        self.n_docs = len(tokens)
        self.doc_len = [len(t) for t in tokens]
        self.avgdl = sum(self.doc_len) / self.n_docs if self.n_docs else 0.0
        # tf per document: term -> count
        self.tf = [Counter(t) for t in tokens]
        # inverted index: term -> {doc_idx: tf}, so search only visits matching docs
        self.postings: dict[str, dict[int, int]] = {}
        for i, counts in enumerate(self.tf):
            for term, c in counts.items():
                self.postings.setdefault(term, {})[i] = c
        self._idf = {t: self._compute_idf(len(p)) for t, p in self.postings.items()}

    def _compute_idf(self, n_t: int) -> float:
        return math.log(1 + (self.n_docs - n_t + 0.5) / (n_t + 0.5))

    def idf(self, term: str) -> float:
        return self._idf.get(term, 0.0)

    def _term_score(self, term: str, tf: int, doc_idx: int) -> float:
        norm = self.k1 * (1 - self.b + self.b * self.doc_len[doc_idx] / self.avgdl)
        return self.idf(term) * tf * (self.k1 + 1) / (tf + norm)

    def score(self, query: str, doc_idx: int) -> float:
        counts = self.tf[doc_idx]
        return sum(
            self._term_score(t, counts[t], doc_idx)
            for t in tokenize(query)
            if t in counts
        )

    def search(self, query: str, k: int = 5) -> list[tuple[int, float]]:
        """Top-k (doc_idx, score), best first. Documents scoring 0 are left out."""
        scores: dict[int, float] = {}
        for term in tokenize(query):
            for i, tf in self.postings.get(term, {}).items():
                scores[i] = scores.get(i, 0.0) + self._term_score(term, tf, i)
        return heapq.nlargest(k, scores.items(), key=lambda kv: kv[1])
