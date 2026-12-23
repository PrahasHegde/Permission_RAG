"""Hybrid retrieval: vector similarity + BM25 keywords, merged by reciprocal rank fusion.

Both halves only ever see chunks the caller is authorized to read. That includes the BM25
statistics: word frequencies are computed over the caller's own readable chunks, so scores
can't hint at what restricted documents contain.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

from .models import RetrievedChunk, User
from .store import VectorStore

_RRF_K = 60
_STOPWORDS = frozenset(
    "a an and any are as at be by can do does for from get has have how i in is it me my of on or our please "
    "tell that the their there this to was we were what when where which who why will with you your".split())


def tokenize(text: str) -> list[str]:
    return [t for t in re.findall(r"\w+", text.lower()) if t not in _STOPWORDS]


def bm25(query: str, texts: list[str], k1: float = 1.5, b: float = 0.75) -> list[float]:
    terms = set(tokenize(query))
    docs = [Counter(tokenize(t)) for t in texts]
    lengths = [sum(d.values()) for d in docs]
    avg = (sum(lengths) / len(lengths) if lengths else 0) or 1
    scores = [0.0] * len(docs)
    for term in terms:
        df = sum(term in d for d in docs)
        if not df:
            continue
        idf = math.log(1 + (len(docs) - df + 0.5) / (df + 0.5))
        for i, d in enumerate(docs):
            if tf := d[term]:
                scores[i] += idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * lengths[i] / avg))
    return scores


class HybridRetriever:
    def __init__(self, store: VectorStore, min_similarity: float = 0.0, lexical_max_chunks: int = 5000):
        self.store = store
        self.min_similarity = min_similarity
        self.lexical_max_chunks = lexical_max_chunks

    def retrieve(self, user: User, queries: list[str], k: int) -> tuple[list[RetrievedChunk], dict[str, Any], dict[str, Any]]:
        """(chunks best-first, access filter used, trace). `queries` are phrasings of one question."""
        pool = max(20, 4 * k)
        found: dict[str, RetrievedChunk] = {}  # by chunk_id, keeping the best similarity to any phrasing
        fused: Counter[str] = Counter()
        spec: dict[str, Any] = {}

        def keep(chunk: RetrievedChunk) -> None:
            if chunk.chunk_id not in found or chunk.distance < found[chunk.chunk_id].distance:
                found[chunk.chunk_id] = chunk

        for q in queries:
            hits, spec = self.store.search(user, q, pool)
            for rank, c in enumerate(hits):
                fused[c.chunk_id] += 1 / (_RRF_K + rank)
                keep(c)

        readable = self.store.authorized_chunks(user, self.lexical_max_chunks)
        if readable:
            texts = [f"{c.title}\n{c.text}" for c in readable]
            for q in queries:
                ranked = sorted(((s, c.chunk_id) for s, c in zip(bm25(q, texts), readable) if s > 0), reverse=True)[:pool]
                for rank, (_, chunk_id) in enumerate(ranked):
                    fused[chunk_id] += 1 / (_RRF_K + rank)
                for c in self.store.score(user, q, [cid for _, cid in ranked if cid not in found]):
                    keep(c)

        relevant = [c for c in found.values() if 1 - c.distance >= self.min_similarity]
        relevant.sort(key=lambda c: (-fused[c.chunk_id], c.distance))
        return relevant[:k], spec, {
            "mode": "vector" if readable is None else "hybrid",
            "queries": queries,
            "candidates": len(found),
            "below_cutoff": len(found) - len(relevant),
            "min_similarity": self.min_similarity,
        }
