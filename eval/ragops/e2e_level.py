"""End-to-end test (paper Table 1, row 3): the full pipeline through the API."""

from __future__ import annotations

import json
from pathlib import Path

from . import clients
from .metrics import mean, percentile

JUDGE_PROMPT = """You are a strict fact checker. Decide whether the ANSWER is fully supported by the CONTEXT.
Reply with JSON only: {{"supported": true or false, "reason": "one short sentence"}}.
"supported" is true only if every factual claim in the ANSWER can be found in the CONTEXT.

CONTEXT:
{context}

QUESTION: {question}

ANSWER: {answer}
"""


def citation_validity(resp: dict) -> float | None:
    cites = resp.get("citations") or []
    if not cites:
        return None
    retrieved = {(r["source"], r["section"]) for r in resp.get("retrieved", [])}
    return sum(1 for c in cites if (c["source"], c["section"]) in retrieved) / len(cites)


def judge_faithfulness(question: str, answer: str, context: str) -> dict:
    try:
        out = clients.judge_json(JUDGE_PROMPT.format(context=context[:6000], question=question, answer=answer))
        return {"supported": bool(out.get("supported")), "reason": str(out.get("reason", ""))[:200]}
    except Exception as exc:  # a judge failure must not look like a pass
        return {"supported": None, "reason": f"judge error: {exc}"}


def run(golden: list[dict], api: str, collection, host_header: str | None = None,  # type: ignore[no-untyped-def]
        labels_file: Path | None = None) -> tuple[dict, list[dict]]:
    rows = []
    for q in golden:
        resp, secs = clients.ask(api, q["question"], host_header)
        row = {"id": q["id"], "type": q["type"], "question": q["question"], "must_abstain": bool(q.get("must_abstain")),
               "answer": resp["answer"], "answered_from_context": resp["answered_from_context"],
               "citation_validity": citation_validity(resp), "seconds": round(secs, 3),
               "request_id": resp["request_id"], "retrieved_ids": [r["chunk_id"] for r in resp["retrieved"]]}
        if resp["answered_from_context"] and resp["retrieved"]:
            ids = row["retrieved_ids"]
            got = collection.get(ids=ids, include=["documents"])
            row["judge"] = judge_faithfulness(q["question"], resp["answer"], "\n\n".join(got["documents"]))
        rows.append(row)
        print(f"  {q['id']:<6}{secs:7.1f}s  abstained={not resp['answered_from_context']}", flush=True)

    abst = [r for r in rows if r["must_abstain"]]
    judged = [r for r in rows if r.get("judge", {}).get("supported") is not None]
    cvs = [r["citation_validity"] for r in rows if r["citation_validity"] is not None]
    secs = [r["seconds"] for r in rows]
    out = {
        "questions": len(rows),
        "faithfulness": round(mean([1.0 if r["judge"]["supported"] else 0.0 for r in judged]), 4) if judged else None,
        "faithfulness_judged": len(judged),
        "abstention_correctness": round(mean([0.0 if r["answered_from_context"] else 1.0 for r in abst]), 4) if abst else None,
        "abstention_n": len(abst),
        "citation_validity": round(mean(cvs), 4) if cvs else None,
        "latency_p50_s": round(percentile(secs, 0.5), 3), "latency_p95_s": round(percentile(secs, 0.95), 3),
        "answerable_answered_rate": round(mean([1.0 if r["answered_from_context"] else 0.0
                                                for r in rows if not r["must_abstain"]]), 4),
    }
    out["judge_agreement"] = judge_agreement(rows, labels_file)
    return out, rows


def judge_agreement(rows: list[dict], labels_file: Path | None) -> dict:
    """Compare the LLM judge with the group's hand labels (eval/ragops/human_labels.json)."""
    if not labels_file or not labels_file.exists():
        return {"computed": False, "note": "no human labels file; run `export-labeling` and label at least 8 answers"}
    labels = json.loads(labels_file.read_text(encoding="utf-8"))
    pairs = [(labels[r["id"]]["supported"], r["judge"]["supported"]) for r in rows
             if r["id"] in labels and r.get("judge", {}).get("supported") is not None]
    if not pairs:
        return {"computed": False, "note": "no overlap between labelled ids and judged answers"}
    return {"computed": True, "labelled": len(pairs), "agreement": round(sum(1 for h, j in pairs if h == j) / len(pairs), 4)}
