"""Part A: incremental ingestion with verification (paper 4.2.1 to 4.2.4).

    python -m pipeline.ingest run               # ingest + verify + incremental update
    python -m pipeline.ingest restore <source>  # roll back to an archived (superseded) version
    python -m pipeline.ingest status            # chunk count per document

The corpus directory is the desired state. On every run:
  1. extract each file and VERIFY it (quality, completeness, recency, uniqueness)
  2. quarantined files are moved to DATA_DIR/quarantine and never indexed
  3. unchanged documents (same sha256) are skipped: zero chunks embedded
  4. changed documents replace only their own chunks
  5. documents removed from the corpus lose all their chunks (no orphans)
  6. superseded versions are copied to DATA_DIR/archive and flagged superseded=true in metadata
  7. the collection's index_version is bumped when anything changed (expires the semantic cache)

Exit code is 0 unless something unexpected failed; quarantine is a normal outcome, not an error.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .config import IndexerSettings, get_settings
from .run import _front_matter, log
from .verify import DocInfo, VerifyResult, verify

SUPPORTED = {".pdf", ".md", ".html", ".htm", ".txt"}


# ---------------------------------------------------------------- data layout / ledger
class DataDir:
    def __init__(self, root: str) -> None:
        self.root = Path(root)
        for name in ("lake", "quarantine", "archive", "reports"):
            (self.root / name).mkdir(parents=True, exist_ok=True)
        self.ledger_path = self.root / "ledger.json"

    def load(self) -> dict[str, dict]:
        if self.ledger_path.exists():
            return json.loads(self.ledger_path.read_text(encoding="utf-8"))
        return {}

    def save(self, ledger: dict[str, dict]) -> None:
        tmp = self.ledger_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(ledger, indent=2, sort_keys=True), encoding="utf-8")
        tmp.replace(self.ledger_path)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


# ---------------------------------------------------------------- discovery
def discover_inbox(corpus_dir: str) -> list[dict]:
    """List candidate documents with whatever metadata the corpus provides.

    Metadata sources: corpus/raw/_index.json (written by fetch.py) or Markdown front matter
    (title, doc_version, superseded). Missing metadata stays empty so that verify can flag it.
    """
    root = Path(corpus_dir)
    entries: list[dict] = []
    indexed: dict[str, dict] = {}
    index = root / "_index.json"
    if index.exists():
        for e in json.loads(index.read_text(encoding="utf-8")):
            indexed[e["file"]] = e
    for path in sorted(root.glob("*")):
        if path.suffix.lower() not in SUPPORTED or path.name.lower().startswith(("readme", "planted")):
            continue
        meta = _front_matter(path) if path.suffix.lower() == ".md" else {}
        e = indexed.get(path.name, {})
        entries.append({
            "path": path,
            "title": e.get("name") or meta.get("title", ""),
            "doc_version": str(e.get("doc_version") or meta.get("doc_version", "")),
            "superseded": bool(e.get("superseded", meta.get("superseded", "false").lower() == "true")),
        })
    return entries


def _strip_front_matter(text: str) -> str:
    lines = text.splitlines()
    if lines and lines[0].strip() == "---":
        for i, line in enumerate(lines[1:], start=1):
            if line.strip() == "---":
                return "\n".join(lines[i + 1 :])
    return text


def load_doc(entry: dict) -> tuple[DocInfo, Any]:
    """Extract one file into a DocInfo (for verify) and a Document (for chunking)."""
    from .extract import extract

    path: Path = entry["path"]
    info = DocInfo(source=path.name, text="", page_count=0, sha256=sha256_file(path),
                   title=entry["title"], doc_version=entry["doc_version"], superseded_hint=entry["superseded"])
    doc = None
    try:
        doc = extract(str(path), entry["doc_version"] or "unknown", entry["superseded"])
        if path.suffix.lower() == ".md":  # front matter is metadata, not content
            for page in doc.pages:
                page.text = _strip_front_matter(page.text)
        info.text = "\n\n".join(p.text for p in doc.pages)
        info.page_count = len(doc.pages)
    except Exception as exc:  # corrupt file: reported by the quality check, not a crash
        info.extraction_error = f"{type(exc).__name__}: {exc}"
    return info, doc


# ---------------------------------------------------------------- the run
def run_ingest(
    settings: IndexerSettings,
    client: Any,
    embed_fn: Callable[[list[str]], list[list[float]]],
    data: DataDir | None = None,
) -> dict:
    from .chunk import chunk
    from .clean import clean
    from .store import bump_index_version, count_by_doc, delete_document, get_or_create_collection
    from .store import replace_document, set_superseded

    data = data or DataDir(settings.data_dir)
    ledger = data.load()
    started = time.perf_counter()

    entries = discover_inbox(settings.corpus_dir)
    loaded = {e["path"].name: (e, *load_doc(e)) for e in entries}
    infos = [info for _, info, _ in loaded.values()]

    result: VerifyResult = verify(infos, embed_fn=embed_fn, near_dup_threshold=settings.near_dup_threshold)
    reports = result.by_source()

    collection = None
    stats = {"documents": len(infos), "indexed": 0, "superseded": 0, "quarantined": 0,
             "skipped_unchanged": 0, "replaced": 0, "added": 0, "deleted": 0,
             "chunks_embedded": 0, "chunks_deleted": 0}
    actions: dict[str, str] = {}
    changed = False

    def col() -> Any:
        nonlocal collection
        if collection is None:
            collection = get_or_create_collection(client, settings, dimension=len(embed_fn(["x"])[0]))
        return collection

    for name, (entry, info, doc) in loaded.items():
        rep = reports[name]
        old = ledger.get(name)
        verdict = rep.verdict
        # rollback state: a restored version stays current, the version it replaced stays superseded
        if old and old.get("restored") and verdict == "superseded":
            verdict = "indexed"
        if old and old.get("rolled_back"):
            verdict = "superseded" if verdict == "indexed" else verdict
        rep.verdict = verdict

        if verdict == "quarantined":
            shutil.copy2(entry["path"], data.root / "quarantine" / name)
            if old:  # it was indexed before and is bad now: do not leave stale chunks behind
                stats["chunks_deleted"] += delete_document(col(), name)
                ledger.pop(name, None)
                changed = True
            stats["quarantined"] += 1
            actions[name] = "quarantined"
            continue

        is_super = verdict == "superseded"
        shutil.copy2(entry["path"], data.root / "lake" / name)
        if is_super:
            shutil.copy2(entry["path"], data.root / "archive" / name)
            stats["superseded"] += 1
        else:
            stats["indexed"] += 1

        if old and old["sha256"] == info.sha256 and old.get("chunks", 0) > 0 and old.get("embed_model") == settings.embed_model:
            stats["skipped_unchanged"] += 1
            actions[name] = "skipped (unchanged)"
            old["superseded_by"] = rep.superseded_by  # remember which version replaced it (needed by restore)
            if bool(old.get("superseded")) != is_super:  # flag flip only: no embedding
                set_superseded(col(), name, is_super)
                old["superseded"] = is_super
                actions[name] = f"flag superseded={is_super} (no re-embed)"
                changed = True
            continue

        chunks = [c for c in chunk(clean(doc), settings.chunk_size, settings.chunk_overlap)]
        for c in chunks:
            c.doc_id, c.content_hash, c.superseded = name, info.sha256, is_super
        vectors = embed_fn([c.text for c in chunks]) if chunks else []
        replace_document(col(), name, chunks, vectors)
        stats["chunks_embedded"] += len(chunks)
        stats["replaced" if old else "added"] += 1
        actions[name] = "replaced" if old else "added"
        changed = True
        ledger[name] = {**(old or {}), "sha256": info.sha256, "doc_version": info.doc_version, "title": info.title,
                        "superseded": is_super, "chunks": len(chunks), "embed_model": settings.embed_model,
                        "superseded_by": rep.superseded_by}
    # documents removed from the corpus: delete every chunk, leave no orphans
    for name in [n for n in ledger if n not in loaded]:
        stats["chunks_deleted"] += delete_document(col(), name)
        ledger.pop(name)
        for sub in ("lake",):
            (data.root / sub / name).unlink(missing_ok=True)
        stats["deleted"] += 1
        actions[name] = "deleted (chunks removed)"
        changed = True

    if changed:
        stats["index_version"] = bump_index_version(col())
    data.save(ledger)

    per_doc = {n: count_by_doc(collection, n) for n in ledger} if collection is not None else {}
    stats["seconds"] = round(time.perf_counter() - started, 2)
    report = {"ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "stats": stats,
              "chunks_per_document": per_doc, "actions": actions,
              "documents": [r.to_dict() for r in result.reports]}
    out = data.root / "reports" / f"verify-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}.json"
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    report["report_file"] = str(out)
    return report


def restore(settings: IndexerSettings, client: Any, source: str, data: DataDir | None = None) -> dict:
    """Rollback: make an archived (superseded) version current again, and supersede the newer one."""
    from .store import bump_index_version, get_or_create_collection, set_superseded

    data = data or DataDir(settings.data_dir)
    ledger = data.load()
    if source not in ledger or not ledger[source].get("superseded"):
        raise SystemExit(f"{source} is not an archived (superseded) document in the ledger")
    collection = get_or_create_collection(client, settings, dimension=768)
    newer = ledger[source].get("superseded_by", "")
    set_superseded(collection, source, False)
    ledger[source].update(superseded=False, restored=True)
    if newer in ledger:
        set_superseded(collection, newer, True)
        ledger[newer].update(superseded=True, rolled_back=True)
    version = bump_index_version(collection)
    data.save(ledger)
    return {"restored": source, "superseded": newer, "index_version": version}


def main() -> int:
    parser = argparse.ArgumentParser(description="RAHBAR ingestion: verify, then update incrementally.")
    parser.add_argument("command", choices=["run", "restore", "status"])
    parser.add_argument("source", nargs="?")
    args = parser.parse_args()
    settings = get_settings()
    from .embed import embed
    from .store import get_client

    client = get_client(settings)
    log("ingest starting", command=args.command, corpus=settings.corpus_dir, data=settings.data_dir,
        embed_model=settings.embed_model)
    if args.command == "run":
        report = run_ingest(settings, client, lambda texts: embed(texts, settings))
        for r in report["documents"]:
            log("verified", source=r["source"], verdict=r["verdict"],
                failed={k: v["reason"] for k, v in r["checks"].items() if not v["pass"]})
        log("ingest finished", **report["stats"], report_file=report["report_file"])
    elif args.command == "restore":
        if not args.source:
            parser.error("restore needs a source file name")
        log("restored", **restore(settings, client, args.source))
    else:
        data = DataDir(settings.data_dir)
        from .store import count_by_doc, get_or_create_collection

        col = get_or_create_collection(client, settings, dimension=768)
        for name, entry in sorted(data.load().items()):
            log("document", source=name, superseded=entry.get("superseded"), ledger_chunks=entry.get("chunks"),
                chroma_chunks=count_by_doc(col, name))
    return 0


if __name__ == "__main__":
    sys.exit(main())
