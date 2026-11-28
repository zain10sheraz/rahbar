#!/usr/bin/env python3
"""Part B: the whole three-level suite in one command.

    python -m eval.ragops.run_suite --api http://localhost:8080 --chroma-host localhost --label baseline

Writes eval/results/suite-<label>-<timestamp>.json (+ .md summary table) and, with --gate-baseline, applies the
release gate (C2) and exits non-zero when it fails. --repeat 2 runs everything twice and reports the difference.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
from pathlib import Path

from . import clients, e2e_level, module_level, retrieval_level
from .gate import evaluate, load_config

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent


def load_golden(path: Path) -> list[dict]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    for r in rows:
        r["must_abstain"] = r["type"] == "unanswerable"
    return rows


def run_once(args: argparse.Namespace, golden: list[dict], seed: int) -> dict:
    random.seed(seed)
    coll = clients.chroma_collection(args.chroma_host, args.chroma_port, args.collection)
    meta = coll.metadata or {}
    print("[module level] embedding", flush=True)
    module = module_level.run()
    print("[component level] retrieval", flush=True)
    retr, _ = retrieval_level.run(golden, coll, seed)
    print("[end-to-end level] answers", flush=True)
    e2e, rows = e2e_level.run(golden, args.api, coll, args.host_header, HERE / "human_labels.json")
    return {"module": module, "retrieval": retr, "e2e": e2e, "rows": rows,
            "collection": {"name": args.collection, "count": coll.count(), "embed_model": meta.get("embed_model"),
                           "index_version": meta.get("index_version")}}


def flat(res: dict) -> dict[str, float]:
    out = {}
    for level in ("module", "retrieval", "e2e"):
        def walk(prefix: str, d: object) -> None:
            if isinstance(d, dict):
                for k, v in d.items():
                    walk(f"{prefix}.{k}", v)
            elif isinstance(d, (int, float)) and not isinstance(d, bool):
                out[prefix] = float(d)
        walk(level, res[level])
    return out


def summary_table(res: dict) -> str:
    m, r, e = res["module"], res["retrieval"]["clean"], res["e2e"]
    n = res["retrieval"]["noise_delta"]
    lines = [f"# Suite result: {res['label']}  ({res['timestamp']})", "",
             f"collection `{res['collection']['name']}` ({res['collection']['count']} chunks, "
             f"embed model {res['collection']['embed_model']}), golden set: {res['golden_questions']} questions", "",
             "| Level | Metric | Value |", "| --- | --- | ---: |",
             f"| Module | mean cosine, paraphrase pairs | {m['mean_cosine_paraphrase']} |",
             f"| Module | mean cosine, unrelated pairs | {m['mean_cosine_unrelated']} |",
             f"| Module | gap | {m['gap']} |",
             f"| Module | embed ms/text (single / batched) | {m['embed_ms_per_text_single']} / {m['embed_ms_per_text_batched']} |",
             f"| Module | determinism, max abs diff | {m['determinism_max_abs_diff']} |",
             f"| Component | recall@3 | {r['recall_at_3']} |", f"| Component | recall@5 | {r['recall_at_5']} |",
             f"| Component | MRR | {r['mrr']} |", f"| Component | nDCG@5 | {r['ndcg_at_5']} |",
             f"| Component | noise (typos) change in recall@5 / nDCG@5 | {n['recall_at_5']:+} / {n['ndcg_at_5']:+} |",
             f"| End-to-end | faithfulness (LLM judge, n={e['faithfulness_judged']}) | {e['faithfulness']} |",
             f"| End-to-end | abstention correctness (n={e['abstention_n']}) | {e['abstention_correctness']} |",
             f"| End-to-end | citation validity | {e['citation_validity']} |",
             f"| End-to-end | latency p50 / p95 (s) | {e['latency_p50_s']} / {e['latency_p95_s']} |",
             f"| End-to-end | judge agreement with hand labels | {json.dumps(e['judge_agreement'])} |"]
    if "repeat_diff" in res:
        lines += ["", "## Run-to-run difference (same seed, two runs)", "", "| Metric | Run 1 | Run 2 | |diff| |",
                  "| --- | ---: | ---: | ---: |"]
        lines += [f"| {k} | {v[0]} | {v[1]} | {v[2]} |" for k, v in res["repeat_diff"].items()]
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", required=True)
    ap.add_argument("--host-header")
    ap.add_argument("--chroma-host", default=os.environ.get("CHROMA_HOST", "localhost"))
    ap.add_argument("--chroma-port", type=int, default=int(os.environ.get("CHROMA_PORT", 8000)))
    ap.add_argument("--collection", default=os.environ.get("CHROMA_COLLECTION", "rahbar"))
    ap.add_argument("--golden", type=Path, default=ROOT / "eval" / "golden.jsonl")
    ap.add_argument("--label", default="run")
    ap.add_argument("--seed", type=int, default=clients.SEED)
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--out-dir", type=Path, default=Path(os.environ.get("RESULTS_DIR", ROOT / "eval" / "results")))
    ap.add_argument("--gate-baseline", type=Path, help="apply the release gate against this baseline result file")
    ap.add_argument("--gate-config", type=Path, default=Path(os.environ.get("GATE_CONFIG", ROOT / "eval" / "gate.yaml")))
    args = ap.parse_args()

    golden = load_golden(args.golden)
    runs = [run_once(args, golden, args.seed) for _ in range(args.repeat)]
    res = runs[0]
    res.update(label=args.label, seed=args.seed, golden_questions=len(golden),
               timestamp=time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()),
               api=args.api, embed_model_env=clients.EMBED_MODEL, judge_model=clients.JUDGE_MODEL)
    if args.repeat > 1:
        a, b = flat(runs[0]), flat(runs[1])
        res["repeat_diff"] = {k: [a[k], b[k], round(abs(a[k] - b[k]), 4)] for k in a if k in b
                              and not k.endswith("_s") and "ms_per" not in k and "latency" not in k}
        res["repeat_diff_latency"] = {k: [a[k], b[k]] for k in a if "latency" in k}
        res["run2_rows"] = runs[1]["rows"]

    args.out_dir.mkdir(parents=True, exist_ok=True)
    stem = args.out_dir / f"suite-{args.label}-{res['timestamp']}"
    stem.with_suffix(".json").write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    stem.with_suffix(".md").write_text(summary_table(res), encoding="utf-8")
    print("\n" + summary_table(res))
    print(f"written: {stem}.json")

    if args.gate_baseline:
        cfg = load_config(args.gate_config)
        base = json.loads(args.gate_baseline.read_text(encoding="utf-8"))
        print(f"release gate (config {args.gate_config}):")
        checks = evaluate(res, base, cfg)
        for name, ok, text in checks:
            print(f"  [{'PASS' if ok else 'FAIL'}] {name}: {text}")
        if not all(c[1] for c in checks):
            print("GATE FAILED: reject")
            return 1
        print("GATE PASSED: release")
    return 0


if __name__ == "__main__":
    sys.exit(main())
