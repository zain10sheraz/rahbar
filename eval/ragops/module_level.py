"""Module-level test (paper Table 1, row 1): embedding quality, speed and determinism."""

from __future__ import annotations

import json
import time
from pathlib import Path

from . import clients
from .metrics import cosine, mean

PAIRS_FILE = Path(__file__).with_name("pairs.json")


def run(sample_texts: list[str] | None = None) -> dict:
    pairs = json.loads(PAIRS_FILE.read_text(encoding="utf-8"))
    para, unrel = pairs["paraphrase"], pairs["unrelated"]
    assert len(para) >= 15 and len(unrel) >= 15, "need at least 15 paraphrase and 15 unrelated pairs"

    def pair_sims(items: list[list[str]]) -> list[float]:
        flat = [t for p in items for t in p]
        vecs = clients.embed(flat)
        return [cosine(vecs[2 * i], vecs[2 * i + 1]) for i in range(len(items))]

    ps, us = pair_sims(para), pair_sims(unrel)

    # embedding time per chunk: one request per text (what the API does per query), after a warm-up call
    texts = (sample_texts or [t for p in para for t in p])[:20]
    clients.embed(["warm-up"])
    per = []
    for t in texts:
        t0 = time.perf_counter()
        clients.embed([t])
        per.append((time.perf_counter() - t0) * 1000)
    t0 = time.perf_counter()
    clients.embed(texts)
    batch_ms = (time.perf_counter() - t0) * 1000 / len(texts)

    # determinism: the same text twice, in separate requests
    a, b = clients.embed([para[0][0]])[0], clients.embed([para[0][0]])[0]
    max_diff = max(abs(x - y) for x, y in zip(a, b))

    return {
        "embedding_model": clients.EMBED_MODEL,
        "paraphrase_pairs": len(para), "unrelated_pairs": len(unrel),
        "mean_cosine_paraphrase": round(mean(ps), 4), "mean_cosine_unrelated": round(mean(us), 4),
        "gap": round(mean(ps) - mean(us), 4),
        "paraphrase_min": round(min(ps), 4), "unrelated_max": round(max(us), 4),
        "embed_ms_per_text_single": round(mean(per), 1), "embed_ms_per_text_batched": round(batch_ms, 1),
        "determinism_max_abs_diff": max_diff,
    }
