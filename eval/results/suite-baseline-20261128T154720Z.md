# Suite result: baseline  (20261128T154720Z)

collection `rahbar` (347 chunks, embed model nomic-embed-text), golden set: 26 questions

| Level | Metric | Value |
| --- | --- | ---: |
| Module | mean cosine, paraphrase pairs | 0.8106 |
| Module | mean cosine, unrelated pairs | 0.3836 |
| Module | gap | 0.427 |
| Module | embed ms/text (single / batched) | 245.4 / 32.8 |
| Module | determinism, max abs diff | 0.0 |
| Component | recall@3 | 0.8333 |
| Component | recall@5 | 0.881 |
| Component | MRR | 0.6627 |
| Component | nDCG@5 | 0.7062 |
| Component | noise (typos) change in recall@5 / nDCG@5 | -0.0953 / -0.0205 |
| End-to-end | faithfulness (LLM judge, n=21) | 0.619 |
| End-to-end | abstention correctness (n=5) | 1.0 |
| End-to-end | citation validity | 1.0 |
| End-to-end | latency p50 / p95 (s) | 3.502 / 7.128 |
| End-to-end | judge agreement with hand labels | {"computed": false, "note": "no human labels file; run `export-labeling` and label at least 8 answers"} |

## Run-to-run difference (same seed, two runs)

| Metric | Run 1 | Run 2 | |diff| |
| --- | ---: | ---: | ---: |
| module.paraphrase_pairs | 15.0 | 15.0 | 0.0 |
| module.unrelated_pairs | 15.0 | 15.0 | 0.0 |
| module.mean_cosine_paraphrase | 0.8106 | 0.8106 | 0.0 |
| module.mean_cosine_unrelated | 0.3836 | 0.3836 | 0.0 |
| module.gap | 0.427 | 0.427 | 0.0 |
| module.paraphrase_min | 0.7076 | 0.7076 | 0.0 |
| module.unrelated_max | 0.4487 | 0.4487 | 0.0 |
| module.determinism_max_abs_diff | 0.0 | 0.0 | 0.0 |
| retrieval.clean.n | 21.0 | 21.0 | 0.0 |
| retrieval.clean.recall_at_3 | 0.8333 | 0.8333 | 0.0 |
| retrieval.clean.recall_at_5 | 0.881 | 0.881 | 0.0 |
| retrieval.clean.mrr | 0.6627 | 0.6627 | 0.0 |
| retrieval.clean.ndcg_at_5 | 0.7062 | 0.7062 | 0.0 |
| retrieval.noise_typos.n | 21.0 | 21.0 | 0.0 |
| retrieval.noise_typos.recall_at_3 | 0.7857 | 0.7857 | 0.0 |
| retrieval.noise_typos.recall_at_5 | 0.7857 | 0.7857 | 0.0 |
| retrieval.noise_typos.mrr | 0.6667 | 0.6667 | 0.0 |
| retrieval.noise_typos.ndcg_at_5 | 0.6857 | 0.6857 | 0.0 |
| retrieval.noise_delta.recall_at_3 | -0.0476 | -0.0476 | 0.0 |
| retrieval.noise_delta.recall_at_5 | -0.0953 | -0.0953 | 0.0 |
| retrieval.noise_delta.mrr | 0.004 | 0.004 | 0.0 |
| retrieval.noise_delta.ndcg_at_5 | -0.0205 | -0.0205 | 0.0 |
| retrieval.by_type.answerable.n | 16.0 | 16.0 | 0.0 |
| retrieval.by_type.answerable.recall_at_3 | 0.9062 | 0.9062 | 0.0 |
| retrieval.by_type.answerable.recall_at_5 | 0.9062 | 0.9062 | 0.0 |
| retrieval.by_type.answerable.mrr | 0.6979 | 0.6979 | 0.0 |
| retrieval.by_type.answerable.ndcg_at_5 | 0.7355 | 0.7355 | 0.0 |
| retrieval.by_type.hard.n | 5.0 | 5.0 | 0.0 |
| retrieval.by_type.hard.recall_at_3 | 0.6 | 0.6 | 0.0 |
| retrieval.by_type.hard.recall_at_5 | 0.8 | 0.8 | 0.0 |
| retrieval.by_type.hard.mrr | 0.55 | 0.55 | 0.0 |
| retrieval.by_type.hard.ndcg_at_5 | 0.6123 | 0.6123 | 0.0 |
| e2e.questions | 26.0 | 26.0 | 0.0 |
| e2e.faithfulness | 0.619 | 0.6667 | 0.0477 |
| e2e.faithfulness_judged | 21.0 | 21.0 | 0.0 |
| e2e.abstention_correctness | 1.0 | 0.8 | 0.2 |
| e2e.abstention_n | 5.0 | 5.0 | 0.0 |
| e2e.citation_validity | 1.0 | 1.0 | 0.0 |
| e2e.answerable_answered_rate | 1.0 | 0.9524 | 0.0476 |
