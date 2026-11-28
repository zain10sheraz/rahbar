"""The real retriever. Yours to build (sections 3.2 and 4.4).

Connection details are already here; the query is not.
"""

from __future__ import annotations

import time

from ..config import Settings
from ..schemas import Passage
from ..services.embedding import embed_text


class ChromaRetriever:
    name = "chroma"

    def __init__(self, settings: Settings) -> None:
        import chromadb  # the thin client, from chromadb-client in requirements.txt
        from chromadb.config import Settings as ChromaSettings

        self.settings = settings
        self._version = ""
        self._version_checked = float("-inf")
        self.client = chromadb.HttpClient(host=settings.chroma_host, port=settings.chroma_port,
                                          settings=ChromaSettings(anonymized_telemetry=False))

    def _embed_query(self, question: str) -> list[float]:
        return embed_text(self.settings, question)

    def index_version(self) -> str:
        """The indexer's build stamp (collection metadata), re-read at most every 10 s.
        The semantic cache uses it to drop answers made against an older index."""
        if time.monotonic() - self._version_checked > 10.0:
            try:
                meta = self.client.get_collection(self.settings.collection).metadata or {}
                self._version = str(meta.get("index_version", ""))
            except Exception:  # keep the last known version; readiness reports Chroma problems
                pass
            self._version_checked = time.monotonic()
        return self._version

    def retrieve(self, question: str, k: int) -> list[Passage]:
        return self.retrieve_ex(question, k)[0]

    def retrieve_ex(self, question: str, k: int) -> tuple[list[Passage], dict]:
        """Like retrieve(), plus facts the trace records: filters, timings, collection and embedding versions."""
        t0 = time.perf_counter()
        query_vector = self._embed_query(question)
        embed_ms = (time.perf_counter() - t0) * 1000
        collection = self.client.get_collection(self.settings.collection)
        cmeta = collection.metadata or {}
        where = {"superseded": False}
        info = {
            "embed_ms": round(embed_ms, 1),
            "filters": where,
            "collection": self.settings.collection,
            "collection_version": str(cmeta.get("index_version", "")),
            "embedding_model": self.settings.embed_model,
            "collection_embed_model": str(cmeta.get("embed_model", "")),
            "reranker": "none",
        }

        # Query top k, filtering out superseded policies
        results = collection.query(
            query_embeddings=[query_vector],
            n_results=k,
            where=where,
        )

        passages: list[Passage] = []
        ids = results.get("ids", [[]])[0]
        documents = results.get("documents", [[]])[0]
        metadatas = results.get("metadatas", [[]])[0]
        distances = results.get("distances", [[]])[0] if "distances" in results else [0.0] * len(ids)

        for chunk_id, doc_text, meta, dist in zip(ids, documents, metadatas, distances):
            # Chroma returns cosine distance; similarity = 1 - distance
            similarity = 1.0 - float(dist) if dist is not None else 0.5
            passages.append(
                Passage(
                    chunk_id=str(chunk_id),
                    text=str(doc_text),
                    source=str(meta.get("source", "unknown")),
                    section=str(meta.get("section", "unknown")),
                    page=int(meta["page"]) if meta.get("page") is not None else None,
                    score=round(similarity, 4),
                    doc_id=str(meta.get("doc_id", meta.get("source", ""))),
                    doc_version=str(meta.get("doc_version", "")),
                )
            )

        return passages, info
