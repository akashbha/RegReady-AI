# RegReady AI — Phase 7 Evaluation Methodology

**Environment:** `SYNTHETIC-MSME-REG-2026` (`ORGANIZER_JOURNEY_CONFIRMED=false`)  
**Scope Notice:** All benchmark inputs, synthetic regulations, fictional business facts, and supporting documents are explicitly development-only synthetic fixtures. No official Indian government thresholds or submissions are represented or executed. Human consenting speaker audio remains explicitly `pending_consenting_speakers` (`0` clips) until real speakers record offline clips locally.

---

## 1. Guiding Principles

1. **Zero Fabricated Numbers:** Every reported metric comes strictly from deterministic execution, persisted benchmark logs, provider `usageMetadata`, or isolated database/UI tests. Unavailable quantities (human audio metrics, unqueried billing invoices) are marked explicitly unavailable rather than estimated.
2. **Cohort Separation:** Audio inputs are never conflated. `human_recorded` (`0` samples), `sarvam_tts_generated` (`17` clean synthesized clips), `tts_degraded_noise` (`3` artificially degraded clips), and `text_transcript_benchmark` (`6` spoken-date normalization tests) are reported in separate cohorts.
3. **Deterministic vs. Experimental LLM Separation:** Authoritative regulatory logic executes solely through `PathDeltaEngine`, `DeterministicCaseService`, and `MinimumQuestionEngine`. Experimental unvalidated LLM-only baselines are isolated inside `app/modules/evaluation_harness/` and never touch case tables or readiness decisions.
4. **Dev / Held-Out Split Discipline:** RAG relevance and abstention parameters in [retrieval.py](../backend/app/modules/knowledge_engine/retrieval.py) were calibrated strictly on the 20-query `dev` split of `retrieval_eval_60_dataset.json` before frozen evaluation on the 40-query `held_out` split.
5. **Reproducible Provenance:** Each run hashes every component dataset (SHA-256), captures the Git commit SHA, records runtime provider identifiers (`gemini-3.5-flash-lite`, `gemini-embedding-2`, `saaras:v4`, `bulbul:v4-flash`), stores exact numerator/denominator pairs, and persists immutable `EvaluationRunRecord` and `EvaluationCaseOutcome` rows to PostgreSQL (`evaluation_runs` and `evaluation_case_results`) reusing migrations `0001`, `0002`, and `0004` without modifying applied schemas.

---

## 2. Unified Benchmark Architecture (`249` Cases Across 7 Suites)

Orchestrated via [runner.py](../backend/app/modules/evaluation_harness/runner.py) and `backend/scripts/run_phase7_evaluation.py`:

| Suite | Code Prefix / Module | Cases | Focus & Methodology |
| :--- | :--- | :---: | :--- |
| **Voice & Extraction** | `VB-*`, `VB-DATE-*` ([voice_suite.py](../backend/app/modules/evaluation_harness/voice_suite.py)) | 26 | Separates `human_recorded` (0), `sarvam_tts_generated` (17), `tts_degraded_noise` (3), and `spoken_date_extraction_cohort` (6). Evaluates WER, CER, exact normalized turnover (lakhs/crores), employee counts, negations/corrections, dates vs. naive ISO-only baseline, and mandatory confirmation gating. |
| **Deterministic Regulatory** | `REG-*` ([regulatory_suite.py](../backend/app/modules/evaluation_harness/regulatory_suite.py)) | 55 | Tests all 7 synthetic rules (`SYN-R-001..007`), threshold boundaries (`-1`, exact, `+1`), explicit null vs. unknown vs. missing vs. conflicting, unconfirmed candidate gating, heritage blockers, and stale source invalidation vs. both an isolated `offline_heuristic_baseline` (handwritten, non-LLM) and a genuine paced `live_gemini_only_baseline` (`gemini-3.5-flash-lite`, `temperature=0.0`, bounded `Retry-After`/jitter/checkpoint). |
| **PathDelta & Minimum Question** | `PD-*`, `MQ-*` ([pathdelta_mq_suite.py](../backend/app/modules/evaluation_harness/pathdelta_mq_suite.py)) | 18 | `12` state transitions comparing incremental dependency-graph evaluation against full recomputation (outcome equivalence, pack invalidation, exact rule evaluations avoided, CPU micro-latency with non-wall-clock caveat) plus `6` multi-turn trajectories comparing dynamic Minimum Question planning against fixed-order questioning. |
| **RAG & CitationGuard** | `RET-*` ([retrieval_suite.py](../backend/app/modules/evaluation_harness/retrieval_suite.py)) | 60 | Compares 4 retrieval configurations (`keyword_only`, `vector_only`, `hybrid_raw_rrf`, `hybrid_citation_guard`) over `dev` (`14` answerable, `6` OOS abstention) and `held_out` (`33` answerable, `7` OOS abstention) queries in both offline deterministic trigram and live `gemini-embedding-2` modes. |
| **Document Intelligence** | `DI-*` ([docintel_suite.py](../backend/app/modules/evaluation_harness/docintel_suite.py)) | 30 | Evaluates `19` synthetic digital PDFs, `6` rasterized scanned PDFs, and `5` PNG documents (clean, noisy, rotated, Gaussian blur r=4.5, low-contrast) across field extraction P/R/F1, contradiction P/R/F1, missing/invalid/wrong-category checks, prompt-injection flagging, page provenance, and CER. Offline marks OCR-required scans `pending`; live uses `GeminiVisionOCRBackend`. |
| **AuthorityBridge & Adversarial** | `ADV-*` ([adversarial_suite.py](../backend/app/modules/evaluation_harness/adversarial_suite.py)) | 40 | Exercises speech/document prompt injections, unauthorized submission/approval/certification claims, unsupported/wrong-env/superseded citations, unmet-condition override attempts, fake/stolen evidence references, RBAC & JWT signature checks, idempotency conflicts (`409`), stale case revisions (`409`), historical invalidated PDF protection, secret redaction, spoofed audio magic bytes, and outage/invalid-resume guards. |
| **Bounded End-to-End Workflows** | `E2E-*` ([e2e_workflow_suite.py](../backend/app/modules/evaluation_harness/e2e_workflow_suite.py)) | 20 | Simulated end-to-end multilingual (`en-IN`, `hi-IN`, `kn-IN`) applicant journeys covering clarification loops, corrections, doc contradictions, AuthorityBridge human escalation/resolution, provider outage recovery, and readiness generation (`simulated_offline_orchestration`). |

---

## 3. Statistical Reporting, Latency & Security Access Model

- **Binomial Confidence Intervals:** 95% Wilson score intervals are computed directly via `wilson_ci_95()` in `metrics_utils.py`.
- **High-Resolution Timing:** Rule-engine cold-start vs. warm execution latency (`cold_warm_probe`) and per-suite latency distributions (`min`, `p50`, `p95`, `max`) use `time.perf_counter_ns()`.
- **Authorized Persistence & Exposure (`GET /api/v1/evaluation/runs`):**
  - Unauthenticated requests receive an empty `EvaluationDashboardResponse` with `unauthenticated_empty_notice` so the UI preserves its honest zero-fabrication notice without leaking stored run metrics or triggering spurious error banners.
  - Authenticated `msme_applicant` tokens receive **HTTP 403** (`role_not_authorized`).
  - Authenticated `reviewer` and `admin` roles may inspect runs and export JSON/CSV reports (`GET /api/v1/evaluation/runs/{run_id}/export`).
  - Only `admin` may trigger on-demand offline evaluation persistence (`POST /api/v1/evaluation/runs/execute`).
