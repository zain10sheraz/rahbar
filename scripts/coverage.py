#!/usr/bin/env python3
"""Part E2/E4: live query coverage against the golden set.

    python scripts/coverage.py --golden eval/golden.jsonl --queries eval/live_queries.jsonl

For each live query, finds the most similar golden question by embedding cosine similarity.
Reports the share above --sim-threshold, groups uncovered queries by topic, and exits non-zero
when coverage is below --min-coverage (default 0.85).
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eval.ragops import clients  # noqa: E402
from eval.ragops.metrics import cosine  # noqa: E402


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main() -> int:
    ap = argparse.ArgumentParser(description="Check live query coverage against golden.jsonl.")
    ap.add_argument("--golden", type=Path, default=ROOT / "eval" / "golden.jsonl")
    ap.add_argument("--queries", type=Path, default=ROOT / "eval" / "live_queries.jsonl")
    ap.add_argument("--sim-threshold", type=float, default=0.72, help="Min cosine similarity to count as covered")
    ap.add_argument("--min-coverage", type=float, default=0.85, help="Min fraction of queries covered to exit 0")
    ap.add_argument("--out", type=Path, help="Optional JSON output path")
    args = ap.parse_args()

    golden = load_jsonl(args.golden)
    live = load_jsonl(args.queries)
    g_vecs = clients.embed([q["question"] for q in golden])
    l_vecs = clients.embed([q["question"] for q in live])

    covered = 0
    uncovered_by_topic: dict[str, list[dict]] = defaultdict(list)
    rows = []
    for q, lv in zip(live, l_vecs):
        best_idx, best_sim = max(enumerate(g_vecs), key=lambda item: cosine(lv, item[1]))
        sim = round(cosine(lv, g_vecs[best_idx]), 4)
        is_cov = sim >= args.sim_threshold
        if is_cov:
            covered += 1
        else:
            uncovered_by_topic[q.get("topic", "other")].append({"id": q["id"], "question": q["question"], "best_sim": sim})
        rows.append({"id": q["id"], "topic": q.get("topic", "other"), "best_golden_id": golden[best_idx]["id"],
                     "best_sim": sim, "covered": is_cov})

    share = round(covered / len(live), 4) if live else 0.0
    print(f"Live queries: {len(live)} | Golden questions: {len(golden)} | Sim threshold: {args.sim_threshold}")
    print(f"Coverage: {covered}/{len(live)} ({share:.1%}) | Required: {args.min_coverage:.1%}")
    if uncovered_by_topic:
        print("\nUncovered queries grouped by topic:")
        for topic, items in sorted(uncovered_by_topic.items()):
            print(f"  [{topic}] ({len(items)}):")
            for it in items:
                print(f"    - {it['id']} (sim={it['best_sim']}): {it['question']}")

    report = {
        "live_queries": len(live),
        "golden_questions": len(golden),
        "sim_threshold": args.sim_threshold,
        "min_coverage": args.min_coverage,
        "covered": covered,
        "coverage_share": share,
        "uncovered_by_topic": dict(uncovered_by_topic),
        "rows": rows,
    }
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(f"\nwritten: {args.out}")

    if share < args.min_coverage:
        print(f"\nCOVERAGE FAIL: {share:.1%} < {args.min_coverage:.1%}")
        return 1
    print(f"\nCOVERAGE PASS: {share:.1%} >= {args.min_coverage:.1%}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
