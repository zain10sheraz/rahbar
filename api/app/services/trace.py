"""Per-query trace record (Assignment 03, D1; paper 5.1 traceability).

One JSON line per query, written to stdout (so `kubectl logs` shows it) and appended to
$TRACE_DIR/traces.jsonl when that directory is mounted (so the report scripts can read it).
"""

from __future__ import annotations

import json
import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any

_LOCK = threading.Lock()


class Trace:
    def __init__(self, trace_id: str, question: str, settings: Any) -> None:
        self.rec: dict[str, Any] = {
            "trace_id": trace_id,
            "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "user_query": question,
            "rewritten_query": None,          # no query rewriting in this pipeline
            "embedding_model": settings.embed_model,
            "embedding_version": "",          # filled from the collection metadata
            "collection": settings.collection,
            "collection_version": "",
            "retrieved": [],
            "filters": {},
            "reranker": "none",
            "reranked_order": [],
            "prompt_hash": None,
            "prompt": None,
            "model": settings.llm_model,
            "model_params": {"provider": settings.llm_provider, "temperature": settings.temperature,
                             "top_k": settings.top_k, "relevance_floor": settings.relevance_floor},
            "response": None,
            "citations": [],
            "answered_from_context": None,
            "guardrail_actions": [],
            "latency_ms": {},
            "cache": "miss",
        }
        self._t0 = time.perf_counter()

    @contextmanager
    def stage(self, name: str):  # type: ignore[no-untyped-def]
        t = time.perf_counter()
        try:
            yield
        finally:
            self.rec["latency_ms"][name] = round(self.rec["latency_ms"].get(name, 0.0) + (time.perf_counter() - t) * 1000, 1)

    def finish(self) -> dict[str, Any]:
        self.rec["latency_ms"]["total"] = round((time.perf_counter() - self._t0) * 1000, 1)
        line = json.dumps(self.rec, default=str, ensure_ascii=False)
        print(line, flush=True)
        trace_dir = os.environ.get("TRACE_DIR", "")
        if trace_dir:
            try:
                path = Path(trace_dir)
                path.mkdir(parents=True, exist_ok=True)
                with _LOCK, (path / "traces.jsonl").open("a", encoding="utf-8") as f:
                    f.write(line + "\n")
            except OSError:
                pass  # the volume is a convenience; stdout is the source of truth
        return self.rec
