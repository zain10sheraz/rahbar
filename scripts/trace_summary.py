#!/usr/bin/env python3
"""D3: summarise a trace log over a time window.

    python scripts/trace_summary.py [--file traces/traces.jsonl] [--since 2026-11-28T00:00:00Z] [--until ...] [--json]
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path


def pct(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    return round(s[min(len(s) - 1, int(round(q * (len(s) - 1))))], 1)


def summarise(records: list[dict]) -> dict:
    n = len(records)
    stages: dict[str, list[float]] = {}
    for r in records:
        for k, v in r.get("latency_ms", {}).items():
            stages.setdefault(k, []).append(float(v))
    top1 = [max((c["score"] for c in r["retrieved"]), default=0.0) for r in records if r["retrieved"]]
    hist = {f"{lo:.1f}-{lo + 0.1:.1f}": sum(1 for v in top1 if lo <= v < lo + 0.1 + (1e-9 if lo >= 0.9 else 0))
            for lo in [i / 10 for i in range(0, 10)]}
    injections = sum(1 for r in records for a in r.get("guardrail_actions", []))
    return {
        "queries": n,
        "cache_hit_rate": round(sum(1 for r in records if r["cache"] == "hit") / n, 3) if n else 0,
        "abstention_rate": round(sum(1 for r in records if r["answered_from_context"] is False) / n, 3) if n else 0,
        "injection_attempts_flagged": injections,
        "top1_similarity": {"mean": round(statistics.mean(top1), 3) if top1 else 0, "min": min(top1, default=0),
                            "max": max(top1, default=0), "histogram": hist},
        "latency_ms_by_stage": {k: {"p50": pct(v, 0.5), "p95": pct(v, 0.95)} for k, v in sorted(stages.items())},
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default="traces/traces.jsonl")
    ap.add_argument("--since", default="")
    ap.add_argument("--until", default="")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    text = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8")
    recs = []
    for line in text.splitlines():
        if line.startswith("{") and '"trace_id"' in line and '"user_query"' in line:
            r = json.loads(line)
            if (not args.since or r["timestamp"] >= args.since) and (not args.until or r["timestamp"] <= args.until):
                recs.append(r)
    out = summarise(recs)
    if args.json:
        print(json.dumps(out, indent=2))
        return 0
    print(f"queries={out['queries']}  cache_hit_rate={out['cache_hit_rate']}  abstention_rate={out['abstention_rate']}"
          f"  injection_attempts_flagged={out['injection_attempts_flagged']}")
    t = out["top1_similarity"]
    print(f"top-1 similarity: mean={t['mean']} min={t['min']} max={t['max']}")
    for bucket, count in t["histogram"].items():
        if count:
            print(f"  {bucket}: {'#' * count} {count}")
    print("latency ms by stage:")
    for stage, v in out["latency_ms_by_stage"].items():
        print(f"  {stage:<10} p50={v['p50']:>9}  p95={v['p95']:>9}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
