"""Component-level test (paper Table 1, row 2): retrieval quality straight from Chroma, no LLM involved.

Applies the same filter the API uses (superseded == false) so the numbers describe production retrieval.
"""

from __future__ import annotations

from . import clients
from .metrics import add_typos, mean, ndcg_at_k, recall_at_k, reciprocal_rank

K = 5


def retrieve(collection, question: str, k: int = K, model: str | None = None) -> list[dict]:  # type: ignore[no-untyped-def]
    vec = clients.embed([question], model=model)[0]
    res = collection.query(query_embeddings=[vec], n_results=k, where={"superseded": False},
                           include=["metadatas", "distances", "documents"])
    out = []
    for cid, meta, dist, text in zip(res["ids"][0], res["metadatas"][0], res["distances"][0], res["documents"][0]):
        out.append({"chunk_id": cid, "doc_id": meta.get("doc_id") or meta.get("source"), "source": meta.get("source"),
                    "section": meta.get("section"), "page": meta.get("page"), "doc_version": meta.get("doc_version"),
                    "score": round(1.0 - float(dist), 4), "text": text})
    return out


def score(rows: list[dict]) -> dict:
    """rows: [{relevant, retrieved}] for answerable questions only."""
    return {
        "n": len(rows),
        "recall_at_3": round(mean([recall_at_k(r["relevant"], r["retrieved"], 3) for r in rows]), 4),
        "recall_at_5": round(mean([recall_at_k(r["relevant"], r["retrieved"], 5) for r in rows]), 4),
        "mrr": round(mean([reciprocal_rank(r["relevant"], r["retrieved"]) for r in rows]), 4),
        "ndcg_at_5": round(mean([ndcg_at_k(r["relevant"], r["retrieved"], 5) for r in rows]), 4),
    }


def run(golden: list[dict], collection, seed: int) -> tuple[dict, dict[str, list[dict]]]:  # type: ignore[no-untyped-def]
    answerable = [q for q in golden if q.get("relevant")]
    clean, noisy, retrieved_by_id = [], [], {}
    for i, q in enumerate(answerable):
        got = retrieve(collection, q["question"])
        retrieved_by_id[q["id"]] = got
        clean.append({"relevant": q["relevant"], "retrieved": got, "type": q["type"]})
        noisy.append({"relevant": q["relevant"], "retrieved": retrieve(collection, add_typos(q["question"], seed + i)),
                      "type": q["type"]})
    base, noise = score(clean), score(noisy)
    by_type = {t: score([r for r in clean if r["type"] == t]) for t in sorted({r["type"] for r in clean})}
    return {
        "clean": base, "noise_typos": noise,
        "noise_delta": {k: round(noise[k] - base[k], 4) for k in ("recall_at_3", "recall_at_5", "mrr", "ndcg_at_5")},
        "by_type": by_type,
        "noise_method": "adjacent-letter swaps in ~35% of words longer than 4 letters (seeded)",
    }, retrieved_by_id
