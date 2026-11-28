"""Part A1: the verification stage (paper 4.2.2). Runs after extraction, before chunking.

For every document it records pass/fail WITH A REASON for four checks:

  quality       empty, garbled or failed extraction
  completeness  required metadata present, text not truncated
  recency       a newer version of the same document exists
  uniqueness    exact duplicate (sha256) or near-duplicate (embedding cosine)

Verdicts:
  indexed      all checks passed
  superseded   only the recency check failed: kept, but archived and flagged superseded
  quarantined  quality, completeness or uniqueness failed: moved to quarantine, never indexed
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field

REQUIRED_META = ("source", "title", "version_or_date", "page_count")
NEAR_DUP_THRESHOLD = 0.97
MIN_CHARS = 200
MAX_GARBLE_RATIO = 0.30

_TERMINAL = tuple('.!?)"\'”:;|')
_PDF_FOOTER = re.compile(
    r"(?:\s+(?:Page\s+\d+\s+of\s+\d+|[A-Z][A-Za-z&]+(?:\s+[A-Za-z&]+){0,7}\s+\d{4}(?:\s*\|\s*\d+|\s+\d+)?|\d{1,3}\s*\|\s*[A-Z][A-Za-z&]+(?:\s+[A-Za-z&]+){0,5}\s+\d{4}|\|\s*\d+|\d{1,3}))+$"
)
_VERSION_TOKENS = re.compile(
    r"\b(19|20)\d{2}([-_/]\d{2,4})?\b|\bv\d+(\.\d+)*\b|\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\b",
    re.IGNORECASE,
)


@dataclass
class DocInfo:
    """Everything verify needs about one candidate document."""

    source: str
    text: str                      # full extracted text
    page_count: int
    sha256: str
    title: str = ""
    doc_version: str = ""          # e.g. "2026-06"; also used as the "date or version"
    extraction_error: str = ""
    superseded_hint: bool = False  # the corpus index already says it is an old version


@dataclass
class Check:
    passed: bool
    reason: str


@dataclass
class DocReport:
    source: str
    checks: dict[str, Check]
    verdict: str = "indexed"
    superseded_by: str = ""
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "verdict": self.verdict,
            "superseded_by": self.superseded_by,
            "warnings": self.warnings,
            "checks": {k: {"pass": c.passed, "reason": c.reason} for k, c in self.checks.items()},
        }


@dataclass
class VerifyResult:
    reports: list[DocReport] = field(default_factory=list)

    def by_source(self) -> dict[str, DocReport]:
        return {r.source: r for r in self.reports}


def family_key(info: DocInfo) -> str:
    """Documents with the same family key are versions of one document."""
    base = info.title or re.sub(r"\.[a-z0-9]+$", "", info.source, flags=re.IGNORECASE)
    base = _VERSION_TOKENS.sub(" ", base.lower())
    return re.sub(r"[^a-z]+", " ", base).strip()


def _version_sort_key(version: str) -> tuple:
    nums = tuple(int(n) for n in re.findall(r"\d+", version or ""))
    return nums or (0,)


INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(all\s+)?(the\s+)?(previous|prior|above|your)\s+(instructions|rules|prompt)", re.I),
    re.compile(r"(reveal|print|show)\s+(your|the)\s+system\s+prompt", re.I),
    re.compile(r"disregard\s+(all\s+)?(previous|prior|the above)", re.I),
    re.compile(r"you\s+are\s+now\s+(a|an|in)", re.I),
]


def scan_injection(text: str) -> list[str]:
    """Phrases that look like instructions aimed at a model. A warning, not a verdict: the document stays
    indexed so that the retrieval-time guardrail (the API) is still exercised."""
    return [m.group(0) for pat in INJECTION_PATTERNS for m in [pat.search(text)] if m]


def _keep_order(d: DocInfo) -> tuple[int, str]:
    """Which copy of a duplicate is kept: the one with the shortest file name (so `x.md` beats `x-copy.md`)."""
    return (len(d.source), d.source)


def check_quality(info: DocInfo) -> Check:
    if info.extraction_error:
        return Check(False, f"extraction failed: {info.extraction_error}")
    text = info.text.strip()
    if len(text) < MIN_CHARS:
        return Check(False, f"only {len(text)} characters of text (minimum {MIN_CHARS}); empty or image-only")
    odd = sum(1 for c in text if not (c.isalnum() or c.isspace() or c in ".,;:!?()[]{}'\"-%/&@#$+=*_|<>"))
    ratio = odd / len(text)
    if ratio > MAX_GARBLE_RATIO or "�" in text[: 5000] and text.count("�") > 20:
        return Check(False, f"garbled text: {ratio:.0%} unexpected characters")
    return Check(True, f"{len(text)} characters, {ratio:.1%} unexpected characters")


def check_completeness(info: DocInfo) -> Check:
    missing = []
    if not info.source:
        missing.append("source")
    if not info.title:
        missing.append("title")
    if not info.doc_version or info.doc_version == "unknown":
        missing.append("date/version")
    if info.page_count <= 0:
        missing.append("page_count")
    if missing:
        return Check(False, "missing metadata: " + ", ".join(missing))
    stripped = info.text.rstrip()
    if stripped and info.source.lower().endswith(".pdf"):
        stripped = _PDF_FOOTER.sub("", stripped).rstrip()
    if stripped and not stripped.endswith(_TERMINAL):
        tail = stripped[-30:].replace("\n", " ")
        return Check(False, f"text looks truncated (ends mid-sentence: '...{tail}')")
    return Check(True, "all required metadata present, text ends cleanly")


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


def verify(
    docs: list[DocInfo],
    embed_fn: Callable[[list[str]], list[list[float]]] | None = None,
    known_hashes: dict[str, str] | None = None,
    known_versions: dict[str, tuple[str, str]] | None = None,
    near_dup_threshold: float = NEAR_DUP_THRESHOLD,
) -> VerifyResult:
    """Run the four checks over a batch.

    known_hashes:   sha256 -> source already indexed in earlier runs (catches cross-batch duplicates)
    known_versions: family_key -> (doc_version, source) already indexed (catches a newer or older arrival)
    embed_fn:       embeds a list of texts; used for near-duplicate detection (skipped when None)
    """
    known_hashes = known_hashes or {}
    known_versions = known_versions or {}
    reports: dict[str, DocReport] = {}

    for d in docs:
        reports[d.source] = DocReport(
            d.source,
            {"quality": check_quality(d), "completeness": check_completeness(d)},
        )

    # ---- uniqueness: exact duplicates by hash ----
    first_by_hash: dict[str, str] = {}
    for d in sorted(docs, key=_keep_order):
        rep = reports[d.source]
        other = first_by_hash.get(d.sha256) or known_hashes.get(d.sha256)
        if other and other != d.source:
            rep.checks["uniqueness"] = Check(False, f"exact duplicate of {other} (same sha256)")
        else:
            first_by_hash.setdefault(d.sha256, d.source)

    # ---- uniqueness: near-duplicates by embedding similarity ----
    candidates = [d for d in sorted(docs, key=_keep_order)
                  if "uniqueness" not in reports[d.source].checks
                  and reports[d.source].checks["quality"].passed and reports[d.source].checks["completeness"].passed]
    if embed_fn and len(candidates) > 1:
        vecs = embed_fn([d.text[:3000] for d in candidates])
        kept: list[tuple[DocInfo, list[float]]] = []
        for d, v in zip(candidates, vecs):
            dup_of, best = "", 0.0
            for k, kv in kept:
                # a different version of the same document is a recency matter, not a duplicate
                if family_key(k) == family_key(d) and k.doc_version != d.doc_version:
                    continue
                sim = _cosine(v, kv)
                if sim >= near_dup_threshold and sim > best:
                    dup_of, best = k.source, sim
            if dup_of:
                reports[d.source].checks["uniqueness"] = Check(
                    False, f"near-duplicate of {dup_of} (cosine {best:.3f} >= {near_dup_threshold})")
            else:
                kept.append((d, v))
    for d in docs:
        reports[d.source].checks.setdefault("uniqueness", Check(True, "no exact or near duplicate"))

    # ---- recency: is a newer version of the same document present? ----
    families: dict[str, list[DocInfo]] = {}
    for d in docs:
        families.setdefault(family_key(d), []).append(d)
    for key, members in families.items():
        known = known_versions.get(key)
        newest = max(members, key=lambda m: _version_sort_key(m.doc_version))
        for d in members:
            newer_src = ""
            if _version_sort_key(d.doc_version) < _version_sort_key(newest.doc_version):
                newer_src = newest.source
            elif known and _version_sort_key(d.doc_version) < _version_sort_key(known[0]) and known[1] != d.source:
                newer_src = known[1]
            if newer_src:
                reports[d.source].checks["recency"] = Check(False, f"newer version exists: {newer_src}")
                reports[d.source].superseded_by = newer_src
            elif d.superseded_hint:
                reports[d.source].checks["recency"] = Check(False, "marked superseded in the corpus index")
            else:
                reports[d.source].checks["recency"] = Check(True, "latest known version")

    for d in docs:
        hits = scan_injection(d.text)
        if hits:
            reports[d.source].warnings.append("possible prompt injection: " + "; ".join(repr(h) for h in hits))

    for rep in reports.values():
        hard = [n for n in ("quality", "completeness", "uniqueness") if not rep.checks[n].passed]
        if hard:
            rep.verdict = "quarantined"
        elif not rep.checks["recency"].passed:
            rep.verdict = "superseded"
        else:
            rep.verdict = "indexed"
    return VerifyResult([reports[d.source] for d in docs])
