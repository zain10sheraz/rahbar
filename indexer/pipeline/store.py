"""Stage 5: Store. The only code in the whole system that writes to Chroma."""

from __future__ import annotations

from typing import Any

from .config import IndexerSettings
from .models import Chunk, new_index_version


def get_client(settings: IndexerSettings) -> Any:
    import chromadb  # the thin client, from chromadb-client in requirements.txt
    from chromadb.config import Settings as ChromaSettings

    return chromadb.HttpClient(host=settings.chroma_host, port=settings.chroma_port,
                               settings=ChromaSettings(anonymized_telemetry=False))


def store(chunks: list[Chunk], vectors: list[list[float]], settings: IndexerSettings) -> int:
    """Write every chunk with its vector and metadata, and record the embedding model
    and vector dimension in the collection metadata (section 4.4). Return the count."""
    client = get_client(settings)
    dimension = len(vectors[0]) if vectors else 768

    # Recreate collection to guarantee consistent metadata and clear superseded items
    try:
        client.delete_collection(settings.collection)
    except Exception:
        pass

    collection = client.create_collection(
        name=settings.collection,
        metadata={
            "hnsw:space": "cosine",
            "embed_model": settings.embed_model,
            "dimension": dimension,
            "index_version": new_index_version(),
        },
    )

    batch_size = 100
    for i in range(0, len(chunks), batch_size):
        chunk_batch = chunks[i : i + batch_size]
        vector_batch = vectors[i : i + batch_size]
        collection.add(
            ids=[c.id for c in chunk_batch],
            documents=[c.text for c in chunk_batch],
            embeddings=vector_batch,
            metadatas=[c.metadata() for c in chunk_batch],
        )

    return int(collection.count())


# ---------------------------------------------------------------------------
# Part A2: incremental operations. Same rule as before: only the indexer writes.
# ---------------------------------------------------------------------------

def get_or_create_collection(client: Any, settings: IndexerSettings, dimension: int) -> Any:
    """Open the collection, creating it (with the embedding pin) only if it is missing.
    Refuses to continue if an existing collection was built with a different model."""
    collection = client.get_or_create_collection(
        name=settings.collection,
        metadata={
            "hnsw:space": "cosine",
            "embed_model": settings.embed_model,
            "dimension": dimension,
            "index_version": new_index_version(),
        },
    )
    meta = collection.metadata or {}
    if meta.get("embed_model") not in (None, settings.embed_model):
        raise RuntimeError(
            f"collection {settings.collection!r} was built with {meta.get('embed_model')!r} but "
            f"EMBED_MODEL is {settings.embed_model!r}; rebuild the collection (python -m pipeline.run)")
    return collection


def bump_index_version(collection: Any) -> str:
    """Stamp a new index_version so the API's semantic cache drops answers from the old index."""
    meta = {k: v for k, v in (collection.metadata or {}).items() if k != "hnsw:space"}
    meta["index_version"] = new_index_version()
    collection.modify(metadata=meta)
    return str(meta["index_version"])


def count_by_doc(collection: Any, doc_id: str) -> int:
    return len(collection.get(where={"doc_id": doc_id}, include=[])["ids"])


def delete_document(collection: Any, doc_id: str) -> int:
    ids = collection.get(where={"doc_id": doc_id}, include=[])["ids"]
    if ids:
        collection.delete(ids=ids)
    return len(ids)


def replace_document(collection: Any, doc_id: str, chunks: list[Chunk], vectors: list[list[float]]) -> int:
    """Replace ONLY this document's chunks: delete its old ones, then add the new ones."""
    delete_document(collection, doc_id)
    for i in range(0, len(chunks), 100):
        part = chunks[i : i + 100]
        collection.add(
            ids=[c.id for c in part],
            documents=[c.text for c in part],
            embeddings=vectors[i : i + 100],
            metadatas=[c.metadata() for c in part],
        )
    return len(chunks)


def set_superseded(collection: Any, doc_id: str, superseded: bool) -> int:
    """Flip the superseded flag on every chunk of a document. No re-embedding needed."""
    got = collection.get(where={"doc_id": doc_id}, include=["metadatas"])
    ids = got["ids"]
    if ids:
        metas = [{**m, "superseded": superseded} for m in got["metadatas"]]
        collection.update(ids=ids, metadatas=metas)
    return len(ids)
