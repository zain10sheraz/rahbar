"""Thin clients the suite uses: Ollama (embeddings, judge), Chroma (read-only), the RAHBAR API."""

from __future__ import annotations

import json
import os
import time

import httpx

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
EMBED_MODEL = os.environ.get("EMBED_MODEL", "nomic-embed-text")
JUDGE_MODEL = os.environ.get("JUDGE_MODEL", os.environ.get("LLM_MODEL", "qwen2.5:3b"))
SEED = int(os.environ.get("EVAL_SEED", "42"))


def embed(texts: list[str], model: str | None = None, url: str | None = None) -> list[list[float]]:
    with httpx.Client(timeout=120.0) as c:
        r = c.post(f"{(url or OLLAMA_URL).rstrip('/')}/api/embed", json={"model": model or EMBED_MODEL, "input": texts})
        r.raise_for_status()
        return r.json()["embeddings"]


def judge_json(prompt: str, url: str | None = None) -> dict:
    """Ask the judge model for a JSON object. temperature 0 and a fixed seed for repeatability."""
    with httpx.Client(timeout=300.0) as c:
        r = c.post(f"{(url or OLLAMA_URL).rstrip('/')}/api/chat", json={
            "model": JUDGE_MODEL, "stream": False, "format": "json",
            "options": {"temperature": 0, "seed": SEED},
            "messages": [{"role": "user", "content": prompt}]})
        r.raise_for_status()
        return json.loads(r.json()["message"]["content"])


def chroma_collection(host: str, port: int, name: str):  # type: ignore[no-untyped-def]
    import chromadb
    from chromadb.config import Settings

    client = chromadb.HttpClient(host=host, port=port, settings=Settings(anonymized_telemetry=False))
    return client.get_collection(name)


def ask(api: str, question: str, host_header: str | None = None, bypass_cache: bool = True) -> tuple[dict, float]:
    """POST /api/ask; returns (response json, client-side seconds)."""
    headers = {"X-Bypass-Cache": "1"} if bypass_cache else {}
    if host_header:
        headers["Host"] = host_header
    t = time.perf_counter()
    with httpx.Client(timeout=300.0, headers=headers) as c:
        r = c.post(f"{api.rstrip('/')}/api/ask", json={"question": question})
        r.raise_for_status()
        return r.json(), time.perf_counter() - t
