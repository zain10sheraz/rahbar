"""Pure metric functions for the RAGOps suite (no network), unit-tested in eval/tests."""

from __future__ import annotations

import math
import random
import re


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def percentile(values: list[float], q: float) -> float:
    """Nearest-rank percentile, q in [0, 1]."""
    if not values:
        return 0.0
    s = sorted(values)
    return s[max(0, min(len(s) - 1, math.ceil(q * len(s)) - 1))]


def is_relevant(retrieved: dict, relevant: dict) -> bool:
    """A retrieved chunk satisfies a ground-truth item {doc, page?}: same document, and the same page when given."""
    doc = retrieved.get("doc_id") or retrieved.get("source")
    if doc != relevant["doc"]:
        return False
    pages = relevant.get("pages") or ([relevant["page"]] if relevant.get("page") is not None else [])
    return not pages or retrieved.get("page") in pages


def recall_at_k(relevant: list[dict], retrieved: list[dict], k: int) -> float:
    """Share of ground-truth items found in the top k."""
    top = retrieved[:k]
    return sum(1 for rel in relevant if any(is_relevant(r, rel) for r in top)) / len(relevant)


def reciprocal_rank(relevant: list[dict], retrieved: list[dict]) -> float:
    for i, r in enumerate(retrieved, 1):
        if any(is_relevant(r, rel) for rel in relevant):
            return 1.0 / i
    return 0.0


def ndcg_at_k(relevant: list[dict], retrieved: list[dict], k: int) -> float:
    """Binary-relevance nDCG: each ground-truth item can be credited once (at its best rank)."""
    credited: set[int] = set()
    dcg = 0.0
    for i, r in enumerate(retrieved[:k], 1):
        for j, rel in enumerate(relevant):
            if j not in credited and is_relevant(r, rel):
                credited.add(j)
                dcg += 1.0 / math.log2(i + 1)
                break
    ideal = sum(1.0 / math.log2(i + 1) for i in range(1, min(len(relevant), k) + 1))
    return dcg / ideal if ideal else 0.0


def add_typos(text: str, seed: int, rate: float = 0.35) -> str:
    """Swap two adjacent inner letters in a share of the longer words. Deterministic for a given seed."""
    rng = random.Random(seed)
    out = []
    for word in text.split(" "):
        core = re.sub(r"[^A-Za-z]", "", word)
        if len(core) >= 5 and rng.random() < rate:
            i = rng.randrange(1, len(word) - 2)
            word = word[:i] + word[i + 1] + word[i] + word[i + 2:]
        out.append(word)
    return " ".join(out)


def mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0
