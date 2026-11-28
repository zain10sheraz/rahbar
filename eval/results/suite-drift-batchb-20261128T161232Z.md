# Suite result: drift-batchb  (20261128T161232Z)

collection `rahbar` (363 chunks, embed model nomic-embed-text), golden set: 26 questions

| Level | Metric | Value |
| --- | --- | ---: |
| Module | mean cosine, paraphrase pairs | 0.8106 |
| Module | mean cosine, unrelated pairs | 0.3836 |
| Module | gap | 0.427 |
| Module | embed ms/text (single / batched) | 239.3 / 30.8 |
| Module | determinism, max abs diff | 0.0 |
| Component | recall@3 | 0.8333 |
| Component | recall@5 | 0.881 |
| Component | MRR | 0.6548 |
| Component | nDCG@5 | 0.6999 |
| Component | noise (typos) change in recall@5 / nDCG@5 | -0.0953 / -0.0142 |
| End-to-end | faithfulness (LLM judge, n=20) | 0.65 |
| End-to-end | abstention correctness (n=5) | 0.8 |
| End-to-end | citation validity | 1.0 |
| End-to-end | latency p50 / p95 (s) | 3.495 / 5.682 |
| End-to-end | judge agreement with hand labels | {"computed": true, "labelled": 9, "agreement": 0.8889} |
