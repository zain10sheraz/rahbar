#!/usr/bin/env python3
"""D2: print the exact context and prompt that produced an answer.

    python scripts/trace_show.py <trace_id> [--file traces/traces.jsonl] [--json]

On a cluster: kubectl logs deploy/rahbar-api -n rahbar | python scripts/trace_show.py <trace_id> --file -
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path


def load(path: str) -> list[dict]:
    text = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    out = []
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("{") and '"trace_id"' in line and '"user_query"' in line:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("trace_id")
    ap.add_argument("--file", default="traces/traces.jsonl")
    ap.add_argument("--json", action="store_true", help="print the raw record")
    args = ap.parse_args()
    matches = [r for r in load(args.file) if r["trace_id"].startswith(args.trace_id)]
    if not matches:
        print(f"no trace starting with {args.trace_id!r} in {args.file}", file=sys.stderr)
        return 1
    r = matches[-1]
    if args.json:
        print(json.dumps(r, indent=2, ensure_ascii=False))
        return 0
    print(f"TRACE {r['trace_id']}   {r['timestamp']}   cache={r['cache']}")
    print(f"QUERY      : {r['user_query']}")
    print(f"EMBEDDING  : {r['embedding_model']} (collection built with {r['embedding_version'] or '?'})")
    print(f"COLLECTION : {r['collection']}  version {r['collection_version'] or '?'}")
    print(f"FILTERS    : {r['filters']}   RERANKER: {r['reranker']}")
    print(f"MODEL      : {r['model']}  {r['model_params']}")
    print("RETRIEVED  :")
    for i, c in enumerate(r["retrieved"], 1):
        used = "used" if c["chunk_id"] in r["reranked_order"] else "below floor"
        print(f"  {i}. {c['chunk_id']}  {c['doc_id']} v{c['doc_version']}  sec={c['section']!r} p{c['page']}  score={c['score']}  [{used}]")
    for a in r["guardrail_actions"]:
        print(f"GUARDRAIL  : {json.dumps(a, ensure_ascii=False)}")
    print(f"LATENCY ms : {r['latency_ms']}")
    if r.get("prompt"):
        system, _, user = r["prompt"].partition("\n[USER]\n")
        digest = hashlib.sha256((system[len("[SYSTEM]\n"):] + "\n---\n" + user).encode("utf-8")).hexdigest()[:16]
        print(f"PROMPT hash={r['prompt_hash']} (recomputed {digest}: {'match' if digest == r['prompt_hash'] else 'MISMATCH'})")
        print("-" * 78)
        print(r["prompt"])
        print("-" * 78)
    else:
        print("PROMPT     : (none: nothing cleared the relevance floor, or the answer came from the cache)")
    print(f"RESPONSE   : {r['response']}")
    print(f"CITATIONS  : {r['citations']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
