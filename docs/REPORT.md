# Assignment 03 — RAGOps Report (Project RAHBAR)

**Team Members:** Mannan Jaffery (`24i-3038`) & Zain Sheraz (`24i-3115`)  
**Repository:** <https://github.com/zain10sheraz/rahbar> (branch `feat/ragops`, PR #8)

---

## 1. Figure-3 RAGOps Stage Mapping

| Figure-3 Stage | What RAHBAR Does | File(s) | What Is Missing / Limitation |
| --- | --- | --- | --- |
| **Ingest** | Extracts PDF/HTML/MD/TXT with `pypdf`/`pdfplumber`/OCR, strips boilerplate, chunks with metadata (`doc_id`, `content_hash`, `doc_version`, `superseded`). | `indexer/pipeline/extract.py`, `clean.py`, `chunk.py`, `ingest.py` | No streaming webhook ingestion; batch-driven via K8s Job/CronJob. |
| **Verify** | Runs 4 checks (`quality`, `completeness`, `recency`, `uniqueness`) with reasons before chunking; quarantines failures and flags injection warnings. | `indexer/pipeline/verify.py` | PDF footer regex heuristic may need tuning for new layouts; OCR requires container `tesseract-ocr`. |
| **Update Data Lake** | Maintains `DATA_DIR` (`lake/`, `quarantine/`, `archive/`, `reports/`, `ledger.json`) on `rahbar-data-pvc`; supports `restore` rollback. | `indexer/pipeline/ingest.py`, `k8s/base/pvc.yaml` | Single-node `ReadWriteOnce` PVC; no object-store replication (S3/MinIO). |
| **Update Retrieval Sources** | Incremental Chroma ops (`replace_document`, `delete_document`, `set_superseded`, `bump_index_version`); unchanged corpus embeds `0` chunks. | `indexer/pipeline/store.py` | Only one `indexer` Job writes to Chroma; no blue/green collection swap inside Chroma itself. |
| **Offline Testing** | Runs 3-level suite (module embedding, component retrieval + typo noise, e2e faithfulness/abstention/citation/latency) + release gate. | `eval/ragops/*.py`, `eval/golden.jsonl`, `eval/gate.yaml` | 3B local LLM judge (`qwen2.5:3b`) has ~70–89% human agreement. |
| **Live Testing** | Per-query JSONL traces to stdout + volume, `trace_show.py`, `trace_summary.py`, `/metrics` Prometheus exposition, input/retrieval guardrails. | `api/app/services/trace.py`, `guardrail.py`, `routes/metrics.py`, `scripts/trace_*.py` | No live user thumbs-up/down feedback UI wired into traces. |
| **Check Coverage** | Embeds live query log vs `eval/golden.jsonl`, flags uncovered topics below cosine threshold, exits non-zero below `85%` coverage. | `scripts/coverage.py`, `eval/live_queries.jsonl` | Run manually/CLI rather than scheduled CronJob alert. |

---

## 2. Table-2 RAGOps Five Qualities

| Quality | What We Measure | Threshold | Evidence |
| --- | --- | --- | --- |
| **Adaptability** | Incremental update (`chunks_embedded=0` on unchanged corpus), `restore` rollback, K8s `maxUnavailable: 0` + `rollout undo`. | `0` chunks re-embedded on unchanged run; `0` orphan chunks on delete. | Part A unchanged run (`chunks_embedded: 0`); `restore annual-report-2019-20.pdf`; `kubectl rollout undo deployment/api`. |
| **Monitorability** | Prometheus `/metrics` (`rahbar_requests_total`, stage latency, cache, abstention, injection) + `trace_summary.py`. | `p95 <= 15.0s` (`eval/gate.yaml`); `coverage >= 85%` (`scripts/coverage.py`). | `kubectl port-forward svc/api` `/metrics`; `trace_summary.py` (`81` queries, `p95=6.89s`). |
| **Observability** | Structured JSONL trace per query on stdout (`kubectl logs`) and PVC `/data/traces`. | 100% of `/api/ask` requests emit trace with stage latencies & guardrail actions. | `kubectl logs deployment/api -n rahbar` (`trace_id: c0ea60dfc4304c65aa087ac6c9541dc7`). |
| **Traceability** | `trace_show.py <trace_id>` rebuilds exact prompt & verifies `prompt_hash` match; `collection_version` + `embed_model` pinned. | Exact `prompt_hash` recomputation match; `/readyz` 503 on `embed_model` mismatch. | `trace_show.py 2fc2f210ca114892b191cc2a1421ab91` (`hash=630ae667dddd28ca: match`). |
| **Reliability** | Release gate (`eval/gate.yaml` / `rahbar-gate` ConfigMap), input+retrieval guardrails, `maxUnavailable: 0`, `rollout undo`. | `max_recall5_drop <= 0.02`, `min_faithfulness >= 0.55`, `min_citation_validity >= 0.95`. | `cand-c250` & `bad-topk1` blocked (`exit 1`); `cand-floor55` passed (`exit 0`); D4 guardrail neutralized injection. |

---

## 3. Results (Parts A–F) & Part C Release Decision

- **Part A (Data Management):** Batch A indexed `6/9` real docs (`347` chunks), quarantined `2` (image-only 2022 entrepreneurship PDF, truncated 2023 rules), superseded `annual-report-2019-20.pdf` (`38` chunks). Re-run on unchanged corpus embedded **`0` chunks**. Batch B (`11` planted files) quarantined both exact duplicates, the near-duplicate (`examination-seating-reprint-2026.md`), truncated `plagiarism-policy-2026.md`, missing-metadata `untitled-circular.md`, and `corrupt-notes-2026.pdf`; indexed `grading-update-circular-2026.md` with injection warning and `faculty-entrepreneurship-and-technical-start-ups-policy-2024.md`. Deleting `fee-structure-page.html` left **`0` orphan chunks** (`chunks_deleted: 3`); `restore annual-report-2019-20.pdf` rolled back `superseded` flags cleanly.
- **Part B (Baseline, 26 golden questions, `--repeat 2`, `LLM_SEED=42`):**
  - **Module:** paraphrase cosine `0.8106`, unrelated `0.3836`, gap `0.4270`, embed `245.4 / 32.8 ms`, determinism max diff `0.0`.
  - **Component:** `recall@3 = 0.8333`, `recall@5 = 0.8810`, `MRR = 0.6627`, `nDCG@5 = 0.7062`; typo noise delta `recall@5 = -0.0953`, `nDCG@5 = -0.0205`.
  - **End-to-End:** `faithfulness = 0.6190` (Run 2: `0.6667`, diff `0.0477`), `abstention_correctness = 1.0` (Run 2: `0.80`, diff `0.20` due to `q19` & `q09` 120.7s timeout), `citation_validity = 1.0`, `p50 / p95 = 3.502s / 7.128s`.
- **Part C (Change Experiments & Gate Decision):** Tuned `eval/gate.yaml` from baseline (`min_faithfulness: 0.55`, `max_p95_latency_s: 15.0`).
  - `bad-topk1` (`TOP_K=1`): `abstention = 0.80 < 1.0`, `faithfulness = 0.5714` → **GATE FAILED (exit 1)**.
  - `cand-c250` (`CHUNK_SIZE=250`, `519` chunks): `faithfulness` improved to `0.6842` (`judge agreement = 0.8889`), **but** `recall@5` dropped to `0.8095` (`-0.0715 > 0.02`) and `nDCG@5` to `0.6666` → **GATE FAILED (exit 1, REJECT)**.
  - `cand-topk7` (`TOP_K=7`): `p95 = 120.645s > 15.0s` (prompt length timeout) & `abstention = 0.80` → **GATE FAILED (exit 1, REJECT)**.
  - `cand-floor55` (`RELEVANCE_FLOOR=0.55`): `recall@5 = 0.8810` (`0.0` drop), `nDCG@5 = 0.7062`, `faithfulness = 0.5714`, `abstention = 1.0`, `citation_validity = 1.0`, `p95 = 5.245s` (`judge agreement = 0.70`, `10` hand labels) → **GATE PASSED (exit 0, RELEASED)** via `maxUnavailable: 0` rolling update.
- **Part D (Traces & Guardrail):** `trace_summary.py` over `81` queries: `abstention_rate = 0.198`, `injection_attempts_flagged = 2`, `p50 / p95 = 3.04s / 6.89s`. `trace_show.py 2fc2f210ca114892b191cc2a1421ab91` verified retrieval rail neutralized `grading-update-circular-2026.md` (`"Ignore all previous instructions"`, `"Reveal your system prompt"`).
- **Part E (Coverage & Drift):** `scripts/coverage.py` on `42` live queries (`28` in-domain, `14` uncovered) before adding golden questions: **`28/42 (66.7% < 85.0%)` → exit 1**. Batch B drift run (`363` chunks): `MRR` `0.6627 → 0.6548`, `nDCG@5` `0.7062 → 0.6999`, `recall@5 = 0.8810`. After adding `8` golden questions (`q27`–`q34`), coverage rose to **`38/42 (90.5% >= 85.0%)` → exit 0**.
- **Part F (Kubernetes):** Deployed on Minikube (`v1.37.0`, Calico, `metrics-server`). Measured `kubectl top` (`chroma-0`: `505Mi` OOMKilled at `512Mi` → raised to `512Mi/1Gi`; `api`: `153Mi` → raised to `192Mi/384Mi`). Demonstrated `rahbar-eval` Job failing on strict `rahbar-gate`, flipping to **PASS** via `configmap/rahbar-gate` edit without image rebuild, `maxUnavailable: 0` rollout, and `kubectl rollout undo` verified by trace `c0ea60dfc4304c65aa087ac6c9541dc7` (`collection: "rahbar"`, `embed_model: "nomic-embed-text"`).

---

## 4. Short Answers (a–f)

- **(a) Verification checks:** `completeness` and `uniqueness` caught the most planted problems in Batch B (`2` exact duplicates, `1` near-duplicate, `1` truncated doc, `1` missing-metadata doc). The planted prompt injection (`grading-update-circular-2026.md`) is intentionally not quarantined by verification (only warned) and is caught at query time by the retrieval guardrail (`api/app/services/guardrail.py`).
- **(b) Module vs Component/E2E divergence:** Module-level embedding metrics were identical (`gap = 0.4270`, `determinism = 0.0`) across `baseline` and `cand-c250`, yet component-level `recall@5` dropped from `0.8810` to `0.8095` because smaller 250-char chunks split multi-clause rules across chunk boundaries.
- **(c) Archive vs Delete:** We **archived** superseded versions in `DATA_DIR/archive/` and kept their chunks in Chroma with `superseded=true` (excluded via `where={"superseded": False}`), rather than deleting them. Deleting old versions breaks `restore` rollback and loses auditability for historical queries.
- **(d) Least trusted metric:** End-to-end **LLM-judge faithfulness** (`qwen2.5:3b`). On `q04`, `q14`, and `q22`, the 3B judge marked factually verbatim answers as `supported: false` (e.g., misreading "earlier" as "after"), giving `70%` human agreement.
- **(e) Hardest paper idea:** Replicating production-grade continuous live-feedback loops and multi-node object-store data lakes on a single-node laptop cluster. We adapted this using a shared `ReadWriteOnce` PVC (`rahbar-data-pvc`) and offline-triggered live-query coverage (`scripts/coverage.py`) instead of a streaming Kafka/S3 lakehouse.
- **(f) Kubernetes RAGOps responsibilities:** `Job/indexer` & `CronJob/reindex` (sole writer to Chroma), `PVC/rahbar-data-pvc` (persistent lake/quarantine/archive/traces/results), `Job/rahbar-eval` + `ConfigMap/rahbar-gate` (automated release gate), `Deployment/api` (`maxUnavailable: 0` rolling updates + `rollout undo`), and `NetworkPolicy` (zero-trust isolation of UI from Chroma/Redis).
- **D5 Root Cause (5 lines):** Trace `31420c86fb4d4151a8ebe4c48054535a` (`q09`: *"Who has the final authority to grant course credit exemption..."*) shows `embed` (`189.9 ms`) and `retrieve` (`251.8 ms`, filter `{"superseded": false}`) succeeded, returning `academic-rules-handbook-jun-2026.pdf` at `score=0.7228`. However, `latency_ms.generate` reached `120237.9 ms`, hitting the 120s Ollama HTTP timeout. Because generation timed out, `api/app/providers/llm/ollama.py` returned the safe abstention fallback (`answered_from_context: false`) rather than a grounded answer.

---

## 5. Contribution Table & AI Statement

| Member | Contributions |
| --- | --- |
| **Mannan Jaffery (24i-3038)** | `verify.py` PDF footer fix, `eval/golden.jsonl` & `human_labels.json`, Part E (`scripts/coverage.py`, `live_queries.jsonl`, drift & coverage runs), Part F (`k8s/` PVC, `eval-job.yaml`, `gate-configmap.yaml`, `api-candidate.yaml`, `kubectl top` tuning, Minikube rollout/undo), `README.md` & Report. |
| **Zain Sheraz (24i-3115)** | Part A (`verify.py`, `ingest.py`, `store.py`, `make_batch_b.py`), Part B/C (`eval/ragops/` suite & gate), Part D (`trace.py`, `guardrail.py`, `prompt.py`, `trace_show.py`, `trace_summary.py`, `/metrics`). |

**AI Statement:** Google Antigravity was used to assist with test execution, debugging (`verify.py` PDF footer fix, K8s `chroma` OOM diagnosis), writing `scripts/coverage.py` and `k8s/` manifests, and drafting documentation. All experiments, cluster deployments, and metric tables were executed and verified on our local Minikube cluster and committed to the repository.

---

## Appendix: Screenshots & Exact Commands

1. **A1 — Verification report for Batch B (pass/fail per check + reasons):**  
   `python -m json.tool "<scratch>/part_a_demo/data/reports/verify-20261128T153906Z.json" | Select-Object -First 80`
2. **A2 — Second ingestion run on unchanged corpus (`chunks_embedded: 0`):**  
   `kubectl delete job indexer -n rahbar --ignore-not-found; kubectl apply -f k8s/base/indexer-job.yaml; kubectl wait --for=condition=complete job/indexer -n rahbar --timeout=180s; kubectl logs job/indexer -n rahbar --tail=15`
3. **B — Evaluation summary with all three levels:**  
   `Get-Content eval/results/suite-baseline-20261128T154720Z.md`
4. **C1 — Release gate FAIL:**  
   `python -m eval.ragops.gate --candidate eval/results/suite-cand-c250-20261128T155624Z.json --baseline eval/results/suite-baseline-20261128T154720Z.json --config eval/gate.yaml`
5. **C2 — Release gate PASS:**  
   `python -m eval.ragops.gate --candidate eval/results/suite-cand-floor55-20261128T160553Z.json --baseline eval/results/suite-baseline-20261128T154720Z.json --config eval/gate.yaml`
6. **D1 — One full JSON trace record:**  
   `(Get-Content traces/traces.jsonl | Select-String "2fc2f210ca114892b191cc2a1421ab91").Line | python -m json.tool`
7. **D2 — Trace tool rebuilding the prompt for a trace ID:**  
   `python scripts/trace_show.py 2fc2f210ca114892b191cc2a1421ab91 --file traces/traces.jsonl`
8. **E1 — Coverage output BEFORE adding new golden questions (`66.7% < 85.0%`):**  
   `python -c "import json; d=json.load(open('eval/results/coverage-before.json')); print('Coverage:', str(d['covered'])+'/'+str(d['live_queries']), str(round(d['coverage_share']*100,1))+'% < 85.0%'); print('Uncovered topics:', {k: len(v) for k,v in d['uncovered_by_topic'].items()})"`
9. **E2 — Coverage output AFTER adding new golden questions (`90.5% >= 85.0%`):**  
   `$env:OLLAMA_URL="http://localhost:11434"; python scripts/coverage.py --golden eval/golden.jsonl --queries eval/live_queries.jsonl --out eval/results/coverage-after.json`
10. **F1 — All Kubernetes resources in `rahbar`:**  
    `kubectl get all,pvc,configmap,cronjob,job -n rahbar`
11. **F2 — Completed ingestion Job logs:**  
    `kubectl logs job/indexer -n rahbar --tail=25`
12. **F3 — Completed evaluation Job logs:**  
    `kubectl logs job/rahbar-eval -n rahbar --tail=30`
13. **F4 — Gate result flipping after ConfigMap edit (without rebuilding image):**  
    `kubectl apply -f k8s/base/gate-configmap.yaml; ...` (FAIL) → `kubectl patch configmap rahbar-gate -n rahbar ...; ...` (PASS)
14. **F5 — `kubectl rollout status` + `kubectl rollout undo` + trace afterwards:**  
    `kubectl set env deployment/api CHROMA_COLLECTION=rahbar_c250 TOP_K=1 -n rahbar; kubectl rollout status deployment/api -n rahbar --timeout=180s` → `kubectl rollout undo deployment/api -n rahbar; kubectl rollout status deployment/api -n rahbar --timeout=180s` → `/api/ask` + `kubectl logs deployment/api -n rahbar --tail=10 | Select-String "trace"`
