#!/usr/bin/env python3
"""C2: the release gate. Compares a candidate result file with the baseline against eval/gate.yaml.

    python -m eval.ragops.gate --candidate eval/results/candidate.json --baseline eval/results/baseline.json \\
        [--config eval/gate.yaml]

Exit code 0 = pass (release), 1 = fail (reject). On Kubernetes gate.yaml is a ConfigMap, so changing a
threshold changes the outcome without rebuilding the image.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

DEFAULTS = {
    "max_recall5_drop": 0.02,        # recall@5 may fall at most 2 points below the baseline
    "max_ndcg5_drop": 0.03,
    "min_faithfulness": 0.70,
    "max_p95_latency_s": 60.0,
    "min_abstention_correctness": "baseline",   # "baseline" = no lower than the baseline; or a number
    "min_citation_validity": 0.95,
}


def load_config(path: Path | None) -> dict:
    cfg = dict(DEFAULTS)
    if path and path.exists():
        cfg.update(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    return cfg


def evaluate(candidate: dict, baseline: dict, cfg: dict) -> list[tuple[str, bool, str]]:
    """Return (check name, passed, explanation) for every threshold."""
    c, b = candidate, baseline
    checks: list[tuple[str, bool, str]] = []

    def add(name: str, ok: bool, text: str) -> None:
        checks.append((name, ok, text))

    r5, br5 = c["retrieval"]["clean"]["recall_at_5"], b["retrieval"]["clean"]["recall_at_5"]
    add("recall@5 drop", br5 - r5 <= cfg["max_recall5_drop"] + 1e-9,
        f"candidate {r5:.4f} vs baseline {br5:.4f} (drop {br5 - r5:+.4f}, max {cfg['max_recall5_drop']})")
    n5, bn5 = c["retrieval"]["clean"]["ndcg_at_5"], b["retrieval"]["clean"]["ndcg_at_5"]
    add("nDCG@5 drop", bn5 - n5 <= cfg["max_ndcg5_drop"] + 1e-9,
        f"candidate {n5:.4f} vs baseline {bn5:.4f} (max drop {cfg['max_ndcg5_drop']})")
    faith = c["e2e"]["faithfulness"]
    add("faithfulness", faith is not None and faith >= cfg["min_faithfulness"],
        f"candidate {faith} (min {cfg['min_faithfulness']})")
    p95 = c["e2e"]["latency_p95_s"]
    add("p95 latency", p95 <= cfg["max_p95_latency_s"], f"candidate {p95}s (max {cfg['max_p95_latency_s']}s)")
    base_abs = b["e2e"]["abstention_correctness"]
    min_abs = base_abs if cfg["min_abstention_correctness"] == "baseline" else float(cfg["min_abstention_correctness"])
    ca = c["e2e"]["abstention_correctness"]
    add("abstention correctness", ca is not None and min_abs is not None and ca >= min_abs - 1e-9,
        f"candidate {ca} (must be >= {min_abs})")
    cv = c["e2e"]["citation_validity"]
    add("citation validity", cv is None or cv >= cfg["min_citation_validity"],
        f"candidate {cv} (min {cfg['min_citation_validity']})")
    return checks


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidate", required=True, type=Path)
    ap.add_argument("--baseline", required=True, type=Path)
    ap.add_argument("--config", type=Path, default=Path("eval/gate.yaml"))
    args = ap.parse_args()
    cfg = load_config(args.config)
    cand = json.loads(args.candidate.read_text(encoding="utf-8"))
    base = json.loads(args.baseline.read_text(encoding="utf-8"))
    print(f"release gate: candidate={cand.get('label')} vs baseline={base.get('label')}  config={args.config}")
    checks = evaluate(cand, base, cfg)
    for name, ok, text in checks:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}: {text}")
    ok = all(c[1] for c in checks)
    print("GATE PASSED: release" if ok else "GATE FAILED: reject")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
