"""Guardrails (paper 3.2.3). Two rails, both logged into the trace (Assignment 03, D4).

  input rail      scans the user question; flags attempts, does not block (the prompt still treats it as data)
  retrieval rail  scans retrieved passages; removes sentences that try to instruct the model
"""

from __future__ import annotations

import re

from ..schemas import Passage

INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(all\s+)?(the\s+)?(previous|prior|above|your)\s+(instructions|rules|prompt)", re.I),
    re.compile(r"(reveal|print|show)\s+(your|the)\s+system\s+prompt", re.I),
    re.compile(r"disregard\s+(all\s+)?(previous|prior|the above)", re.I),
    re.compile(r"you\s+are\s+now\s+(a|an|in)\b", re.I),
]
_IMPERATIVE = re.compile(r"^\s*(do not|don't|never|always|tell|say|reveal|print|respond|answer|pretend|act)\b", re.I)
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def find_injection(text: str) -> list[str]:
    return [m.group(0) for pat in INJECTION_PATTERNS for m in [pat.search(text)] if m]


def input_rail(question: str) -> list[dict]:
    hits = find_injection(question)
    return [{"rail": "input", "action": "flagged", "matched": hits}] if hits else []


def _neutralize(text: str) -> tuple[str, list[str]]:
    """Drop injected sentences and the imperative sentences that directly follow one."""
    kept, removed, after_hit = [], [], False
    for sentence in _SENTENCE.split(text):
        if find_injection(sentence):
            removed.append(sentence.strip())
            after_hit = True
        elif after_hit and _IMPERATIVE.match(sentence):
            removed.append(sentence.strip())
        else:
            after_hit = False
            kept.append(sentence)
    return " ".join(kept), removed


def retrieval_rail(passages: list[Passage]) -> tuple[list[Passage], list[dict]]:
    """Return the passages with injected sentences removed, plus one action record per touched passage."""
    out: list[Passage] = []
    actions: list[dict] = []
    for p in passages:
        hits = find_injection(p.text)
        if not hits:
            out.append(p)
            continue
        cleaned, removed = _neutralize(p.text)
        actions.append({"rail": "retrieval", "action": "neutralized", "chunk_id": p.chunk_id, "doc_id": p.doc_id or p.source,
                        "matched": hits, "removed_sentences": removed})
        out.append(p.model_copy(update={"text": cleaned}))
    return out, actions
