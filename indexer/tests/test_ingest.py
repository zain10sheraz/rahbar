"""Part A tests: verification checks and incremental ingestion, with an in-memory Chroma fake."""

from __future__ import annotations

import hashlib
from pathlib import Path

from pipeline.config import IndexerSettings
from pipeline.ingest import DataDir, restore, run_ingest
from pipeline.store import count_by_doc
from pipeline.verify import DocInfo, family_key, verify


class FakeCollection:
    def __init__(self, metadata):
        self.metadata, self.rows = dict(metadata), {}

    @staticmethod
    def _match(meta, where):
        return all(meta.get(k) == v for k, v in (where or {}).items())

    def add(self, ids, documents, embeddings, metadatas):
        for i, d, m in zip(ids, documents, metadatas):
            self.rows[i] = {"doc": d, "meta": dict(m)}

    def get(self, where=None, include=None):
        ids = [i for i, r in self.rows.items() if self._match(r["meta"], where)]
        return {"ids": ids, "metadatas": [self.rows[i]["meta"] for i in ids]}

    def delete(self, ids):
        for i in ids:
            self.rows.pop(i, None)

    def update(self, ids, metadatas):
        for i, m in zip(ids, metadatas):
            self.rows[i]["meta"] = dict(m)

    def modify(self, metadata):
        self.metadata = dict(metadata)

    def count(self):
        return len(self.rows)


class FakeClient:
    def __init__(self):
        self.cols = {}

    def get_or_create_collection(self, name, metadata):
        return self.cols.setdefault(name, FakeCollection(metadata))


def fake_embed(texts):
    """Bag-of-words hash vectors: similar texts get similar vectors."""
    out = []
    for t in texts:
        v = [0.0] * 64
        for w in t.lower().split():
            v[int(hashlib.md5(w.encode()).hexdigest(), 16) % 64] += 1.0
        out.append(v)
    return out


GOOD = "# Rules\n\n## 1. Attendance\n\nA student must attend at least 80 percent of lectures. " * 8 + "\n\nEnd of rules.\n"


def doc(corpus: Path, name: str, body: str, title: str, version: str, superseded="false"):
    (corpus / name).write_text(
        f"---\ntitle: {title}\ndoc_version: {version}\nsuperseded: {superseded}\n---\n{body}", encoding="utf-8")


def make(tmp_path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    s = IndexerSettings(embed_model="t", chroma_host="x", chroma_port=1, collection="c", corpus_dir=str(corpus),
                        chunk_size=40, chunk_overlap=5, ollama_url="", data_dir=str(tmp_path / "data"))
    return corpus, s, FakeClient(), DataDir(s.data_dir)


def test_each_check_fails_with_a_reason():
    ok = dict(page_count=1, sha256="a", title="T", doc_version="2026")
    docs = [
        DocInfo(source="empty.md", text="", **{**ok, "sha256": "e"}),
        DocInfo(source="nometa.md", text=GOOD, page_count=1, sha256="m"),
        DocInfo(source="trunc.md", text=GOOD.rstrip()[:-6] + " and the", **{**ok, "sha256": "t"}),
        DocInfo(source="a.md", text=GOOD, **{**ok, "title": "Alpha Rules", "sha256": "x"}),
        DocInfo(source="b.md", text=GOOD, **{**ok, "title": "Beta Rules", "sha256": "x"}),
    ]
    rep = verify(docs, embed_fn=fake_embed).by_source()
    assert not rep["empty.md"].checks["quality"].passed
    assert "missing metadata" in rep["nometa.md"].checks["completeness"].reason
    assert "truncated" in rep["trunc.md"].checks["completeness"].reason
    assert "exact duplicate of a.md" in rep["b.md"].checks["uniqueness"].reason
    assert rep["b.md"].verdict == "quarantined" and rep["a.md"].verdict == "indexed"


def test_near_duplicate_and_recency():
    base = dict(page_count=1, title="Fee Policy")
    a = DocInfo(source="fees-2024.md", text=GOOD, sha256="1", doc_version="2024", **base)
    b = DocInfo(source="fees-2026.md", text=GOOD.replace("80", "75"), sha256="2", doc_version="2026", **base)
    rep = verify([a, b], embed_fn=fake_embed, near_dup_threshold=0.9).by_source()
    assert rep["fees-2024.md"].verdict == "superseded" and rep["fees-2024.md"].superseded_by == "fees-2026.md"
    assert rep["fees-2026.md"].verdict == "indexed"          # a newer version is not a "duplicate"
    c = DocInfo(source="copy.md", text=GOOD + " ", sha256="3", doc_version="2026", page_count=1, title="Other")
    d = DocInfo(source="orig.md", text=GOOD, sha256="4", doc_version="2026", page_count=1, title="Another")
    rep = verify([d, c], embed_fn=fake_embed, near_dup_threshold=0.99).by_source()
    assert "near-duplicate of copy.md" in rep["orig.md"].checks["uniqueness"].reason  # first by name is kept


def test_family_key_ignores_versions():
    a = DocInfo(source="Academic_Rules_2023.pdf", text="", page_count=1, sha256="")
    b = DocInfo(source="Academic_Rules_2026.pdf", text="", page_count=1, sha256="")
    assert family_key(a) == family_key(b) == "academic rules"


def test_unchanged_corpus_embeds_zero_chunks(tmp_path):
    corpus, s, client, data = make(tmp_path)
    doc(corpus, "a.md", GOOD, "Alpha", "2026")
    doc(corpus, "b.md", GOOD.replace("attend", "skip"), "Beta", "2026")
    first = run_ingest(s, client, fake_embed, data)
    assert first["stats"]["chunks_embedded"] > 0
    second = run_ingest(s, client, fake_embed, data)
    assert second["stats"]["chunks_embedded"] == 0 and second["stats"]["skipped_unchanged"] == 2


def test_changed_doc_replaces_only_its_chunks_and_delete_leaves_no_orphans(tmp_path):
    corpus, s, client, data = make(tmp_path)
    doc(corpus, "a.md", GOOD, "Alpha", "2026")
    doc(corpus, "b.md", GOOD.replace("attend", "skip"), "Beta", "2026")
    run_ingest(s, client, fake_embed, data)
    col = client.cols["c"]
    b_ids = set(col.get(where={"doc_id": "b.md"})["ids"])
    doc(corpus, "a.md", GOOD + "\n\n## 2. New\n\nA brand new clause about fees and deadlines.\n", "Alpha", "2026")
    rep = run_ingest(s, client, fake_embed, data)
    assert rep["actions"]["a.md"] == "replaced" and rep["actions"]["b.md"].startswith("skipped")
    assert set(col.get(where={"doc_id": "b.md"})["ids"]) == b_ids
    (corpus / "b.md").unlink()
    rep = run_ingest(s, client, fake_embed, data)
    assert rep["actions"]["b.md"].startswith("deleted") and count_by_doc(col, "b.md") == 0
    assert all(r["meta"]["doc_id"] == "a.md" for r in col.rows.values())


def test_superseded_archived_excluded_and_restorable(tmp_path):
    corpus, s, client, data = make(tmp_path)
    doc(corpus, "rules-2023.md", GOOD, "Rules", "2023")
    run_ingest(s, client, fake_embed, data)
    col = client.cols["c"]
    assert all(r["meta"]["superseded"] is False for r in col.rows.values())
    doc(corpus, "rules-2026.md", GOOD.replace("80", "75"), "Rules", "2026")
    rep = run_ingest(s, client, fake_embed, data)
    old = col.get(where={"doc_id": "rules-2023.md"})
    assert all(m["superseded"] is True for m in old["metadatas"])
    assert (data.root / "archive" / "rules-2023.md").exists()
    assert rep["actions"]["rules-2023.md"].startswith("flag superseded")
    restore(s, client, "rules-2023.md", data)
    assert all(m["superseded"] is False for m in col.get(where={"doc_id": "rules-2023.md"})["metadatas"])
    assert all(m["superseded"] is True for m in col.get(where={"doc_id": "rules-2026.md"})["metadatas"])
    run_ingest(s, client, fake_embed, data)   # the rollback survives the next run
    assert all(m["superseded"] is False for m in col.get(where={"doc_id": "rules-2023.md"})["metadatas"])


def test_quarantine_moves_file_and_never_indexes(tmp_path):
    corpus, s, client, data = make(tmp_path)
    doc(corpus, "good.md", GOOD, "Good", "2026")
    (corpus / "bad.md").write_text("---\ntitle: Bad\ndoc_version: 2026\n---\nshort", encoding="utf-8")
    rep = run_ingest(s, client, fake_embed, data)
    assert (data.root / "quarantine" / "bad.md").exists()
    assert count_by_doc(client.cols["c"], "bad.md") == 0 and rep["stats"]["quarantined"] == 1


def test_batch_b_verdicts_match_the_planted_problems(tmp_path):
    """Regression: the original (not the -copy) is kept, and a metadata-less near-copy cannot knock out the original."""
    batch = Path(__file__).resolve().parents[2] / "corpus" / "batch_b"
    _, s, client, data = make(tmp_path)
    s = IndexerSettings(**{**s.__dict__, "corpus_dir": str(batch), "chunk_size": 120})
    verdicts = {d["source"]: d["verdict"] for d in run_ingest(s, client, fake_embed, data)["documents"]}
    assert verdicts["library-borrowing-policy-2026.md"] == "indexed"
    assert verdicts["library-borrowing-policy-2026-copy.md"] == "quarantined"
    assert verdicts["untitled-circular.md"] == "quarantined"
    assert verdicts["plagiarism-policy-2026.md"] == "quarantined"
    assert verdicts["corrupt-notes-2026.pdf"] == "quarantined"
    assert verdicts["grading-update-circular-2026.md"] == "indexed"
    assert "PLANTED.md" not in verdicts
