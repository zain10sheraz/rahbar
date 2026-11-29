"""Turns a question into an AskResponse. This is where the query pipeline lives.

Every call also writes one trace record (services/trace.py) covering each stage.
"""

from __future__ import annotations

import logging

from ..config import Settings
from ..logjson import request_id_var
from ..providers.llm.base import LLMProvider
from ..providers.llm.prompt import build_prompt, prompt_hash
from ..retrieval.base import Retriever
from ..routes import metrics as m
from ..schemas import AskResponse, RetrievedRef
from .cache import SemanticCache
from .guardrail import input_rail, retrieval_rail
from .trace import Trace

log = logging.getLogger("rahbar.answer")


def _is_fallback(reasoning: str) -> bool:
    r = reasoning.lower()
    return "fallback" in r or "failed validation" in r


def answer_question(
    question: str,
    retriever: Retriever,
    provider: LLMProvider,
    settings: Settings,
    cache: SemanticCache,
    use_cache: bool = True,
) -> AskResponse:
    rid = request_id_var.get()
    trace = Trace(rid, question, settings)

    # 0. Input rail: flag (not block) instructions aimed at the model
    trace.rec["guardrail_actions"].extend(input_rail(question))
    if trace.rec["guardrail_actions"]:
        m.INJECTIONS.labels(where="input").inc()

    # 1. Check semantic cache
    with trace.stage("cache"):
        hit = cache.lookup(question) if use_cache else None
    if hit is not None:
        log.info("cache hit", extra={"similarity": round(hit[1], 4)})
        m.CACHE_LOOKUPS.labels(result="hit").inc()
        m.STAGE_LATENCY.labels(stage="cache").observe(trace.rec["latency_ms"]["cache"] / 1000)
        cached = hit[0].model_copy(update={"request_id": rid})
        trace.rec.update(cache="hit", response=cached.answer, citations=[c.model_dump() for c in cached.citations],
                         answered_from_context=cached.answered_from_context,
                         retrieved=[r.model_dump() for r in cached.retrieved])
        trace.finish()
        return cached
    if use_cache:
        m.CACHE_LOOKUPS.labels(result="miss").inc()

    # 2. Retrieve passages
    with trace.stage("retrieve"):
        if hasattr(retriever, "retrieve_ex"):
            raw_passages, info = retriever.retrieve_ex(question, k=settings.top_k)
        else:
            raw_passages, info = retriever.retrieve(question, k=settings.top_k), {}
    trace.rec["latency_ms"]["embed"] = info.get("embed_ms", 0.0)
    trace.rec.update(
        filters=info.get("filters", {}), reranker=info.get("reranker", "none"),
        collection=info.get("collection", settings.collection), collection_version=info.get("collection_version", ""),
        embedding_version=info.get("collection_embed_model", ""),
    )
    trace.rec["retrieved"] = [
        {"chunk_id": p.chunk_id, "doc_id": p.doc_id or p.source, "doc_version": p.doc_version, "source": p.source,
         "section": p.section, "page": p.page, "score": p.score}
        for p in raw_passages
    ]
    if raw_passages:
        m.TOP1_SIMILARITY.observe(max(p.score for p in raw_passages))

    # 3. Apply relevance floor filter, then the retrieval rail
    passages = [p for p in raw_passages if p.score >= settings.relevance_floor]
    passages, rail_actions = retrieval_rail(passages)
    for a in rail_actions:
        m.INJECTIONS.labels(where="retrieval").inc()
        trace.rec["guardrail_actions"].append(a)
    trace.rec["reranked_order"] = [p.chunk_id for p in passages]

    # 4. Generate answer from context
    if passages:
        system, user = build_prompt(question, passages)
        trace.rec.update(prompt=f"[SYSTEM]\n{system}\n[USER]\n{user}", prompt_hash=prompt_hash(system, user))
    with trace.stage("generate"):
        answer = provider.generate(question, passages)

    # 5. Citation verification: ensure cited sources match retrieved passages
    valid_retrieved_pairs = {(p.source, p.section) for p in passages}
    verified_citations = [
        c for c in answer.citations if (c.source, c.section) in valid_retrieved_pairs
    ]

    log.info(
        "answered",
        extra={
            "retriever": retriever.name,
            "provider": provider.name,
            "top_k": settings.top_k,
            "chunk_ids": [p.chunk_id for p in raw_passages],
            "scores": [round(p.score, 4) for p in raw_passages],
            "answered_from_context": answer.answered_from_context,
            "abstained": not answer.answered_from_context,
            "relevance_floor": settings.relevance_floor,
        },
    )

    response = AskResponse(
        request_id=rid,
        answer=answer.answer,
        citations=verified_citations,
        answered_from_context=answer.answered_from_context,
        confidence=answer.confidence,
        retrieved=[
            RetrievedRef(
                chunk_id=p.chunk_id, source=p.source, section=p.section, page=p.page, score=p.score
            )
            for p in raw_passages
        ],
        provider=provider.name,
    )

    # 6. Store in cache if eligible
    if use_cache:
        cache.store(question, response)

    for stage in ("retrieve", "generate"):
        m.STAGE_LATENCY.labels(stage=stage).observe(trace.rec["latency_ms"].get(stage, 0.0) / 1000)
    if not answer.answered_from_context:
        m.ABSTENTIONS.inc()
    if _is_fallback(answer.reasoning):
        m.FALLBACKS.inc()
    trace.rec.update(response=answer.answer, citations=[c.model_dump() for c in verified_citations],
                     answered_from_context=answer.answered_from_context)
    trace.finish()
    return response
