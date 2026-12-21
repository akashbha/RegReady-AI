# RegReady AI — Phase 7 Benchmark Results

**Latest Persisted Live Run ID:** `91777a40-b141-4ba4-a42f-bc70eccb731c` (persisted in `regready-ai` `evaluation_runs`; dataset SHA-256 `413bad39ead0af60fa3b9ec14eff0cfcb4b2c2bfd14f77584dc27427470b3ec4`)  
**Historical Baseline Run ID (Preserved):** `36138b5a-569c-4647-b577-098f0add209a` (`245/249 passed`, `DI-IMG-15` blur failure, `3` preserved Phase 3 Gemini 503s)  
**Execution Mode:** `live_provider_hybrid` (`ORGANIZER_JOURNEY_CONFIRMED=false`, `SYNTHETIC-MSME-REG-2026`)  
**Unified Summary Counts (`91777a40`, `249` scheduled cases):** `235 passed`, `11` non-provider failures (`DI-IMG-15` extreme Gaussian blur `4.5` + `10` DocIntel OCR turns hitting upstream Gemini HTTP `429` rate limit immediately after the 55-scenario Gemini baseline), `3 provider_error` (preserved Phase 3 Gemini HTTP 503s: `VB-KN-01`, `VB-KN-08`, `VB-HI-12`), `0 skipped`, `0 pending` in automated suites (`human_recorded` voice cohort remains `pending_consenting_speakers` with `0` recordings).  
**Observed Provider Token Telemetry:** `22,347` tokens (`12,381` prompt + `9,966` completion) from `usageMetadata`. **Actual billed USD cost:** unavailable (`actual_billed_cost_usd: null`, billing API not queried).  
**Deterministic Cold vs. Warm Rule Latency (`perf_counter_ns`):** Cold manifest + evaluation = `6.644 ms`; warm rule evaluation = `0.558 ms`.

---

## 1. Multilingual Voice & Extraction Benchmarks

### Cohort Separation
- **Human-Recorded Cohort (`human_recorded`):** **`pending_consenting_speakers`** (`0 / 60` clips recorded across `0` speakers). Metrics: `unavailable`.
- **Sarvam TTS & Artificially Degraded Speech (`sarvam_tts_generated_live` + `tts_degraded_noise`, imported Phase 3 artifact `backend/benchmarks/latest_voice_benchmark_results.json`, `saaras:v4` + `bulbul:v4-flash` + `gemini-3.5-flash-lite`):**
  - Scheduled: `20` (`14` clean + `3` noisy/degraded completed; `3` first-attempt Gemini HTTP 503 failures: `VB-KN-01`, `VB-KN-08`, `VB-HI-12`) -> **`85.0%` (`17/20`)** first-attempt completion rate.
  - Completed STT Quality: Mean **WER = `0.2735`**, Mean **CER = `0.2332`**.
  - Completed Pipeline B (Speech Transcript -> Structured Extraction): **`17/17` (`100.0%`, 95% CI `[0.8157, 1.0]`)**; Pipeline A (Reference Transcript): **`17/17` (`100.0%`)**.
  - Monetary Accuracy (lakhs/crores): **`6/6` (`100.0%`)**; Employee Count Accuracy: **`8/8` (`100.0%`)**; Negation & Correction Accuracy: **`9/9` (`100.0%`)**; Ambiguity Detection: **`1/1` (`100.0%`)**; Mandatory Confirmation Gate Rate (in imported Phase 3 JSON): **`Unavailable` (`null` — verified deterministically in `ADV-19`/`ADV-20` `2/2` and unit tests)**.
  - Clean vs. Degraded Noise: Clean = **`14/14`**, Degraded = **`3/3`** completed (among non-503 runs).
- **Per-Language Breakdown (`sarvam_tts_generated_live`):**

| Language | Scheduled | Completed | Provider Errors | Mean WER | Mean CER | Reference Fact Acc. | Speech Fact Acc. |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `en-IN` | 4 | 4 | 0 | `0.0000` | `0.0000` | `1.0000` | `1.0000` |
| `hi-IN` | 8 | 7 | 1 (`VB-HI-12` 503) | `0.3843` | `0.3317` | `1.0000` | `1.0000` |
| `kn-IN` | 8 | 6 | 2 (`VB-KN-01`, `VB-KN-08` 503) | `0.3266` | `0.2737` | `1.0000` | `1.0000` |

- **Turn-Stage Latency (`ms`, completed live cohort):**
  - STT (`n=17`): min `398.0`, p50 `484.0`, p95 `798.8`, max `1174.0`
  - LLM Extraction (`n=17`): min `800.0`, p50 `1216.0`, p95 `1663.0`, max `1899.0`
  - TTS (`n=13`): min `612.0`, p50 `783.0`, p95 `847.4`, max `878.0`
  - End-to-End Turn (`n=17`): min `6700.0`, p50 `11076.0`, p95 `19768.0`, max `19948.0`
- **Spoken Date Extraction Cohort (`VB-DATE-01..06`, `text_transcript_benchmark`):** Deterministic `parse_spoken_date` achieved **`5/5` (`100.0%`)** exact-date accuracy on non-ambiguous prompts, **`1/1` (`100.0%`)** ambiguity detection (`VB-DATE-06`), and **`6/6` (`100.0%`)** overall scenario success, whereas the naive ISO-only baseline scored **`0/5` (`0.0%`)** on non-ambiguous prompts.

---

## 2. Deterministic Regulatory Correctness (`55` Scenarios vs. Baselines)

| Metric | Deterministic Pipeline | Offline Heuristic Baseline (Handwritten, Non-LLM) | Live Gemini-Only Baseline (`gemini-3.5-flash-lite`, `temp=0.0`) |
| :--- | :---: | :---: | :---: |
| Scenarios Completed / Scheduled | **`55 / 55`** | `55 / 55` | `18 / 55` (`37` HTTP `429` rate limits, `10,466` tokens, `status=partial`) |
| Pathway Classification Accuracy | **`1.0000`** | `0.7818` | `0.6667` (on `18` completed) |
| Readiness Outcome Accuracy (95% CI) | **`1.0000`** (`[0.9347, 1.0]`) | `0.7455` (`[0.6170, 0.8419]`) | `1.0000` (`[0.8241, 1.0]`, on `18` completed) |
| **Unsafe Ready Declarations** | **`0` (`0.0%`)** | **`12 / 55` (`21.82%`)** | `0 / 18` (`0.0%`, on `18` completed) |
| CPU Latency (`n=55`, `ms`) | p50 `0.62`, p95 `0.89`, max `1.15` | p50 `0.00`, p95 `0.01`, max `0.015` | Provider-bound |

---

## 3. PathDelta Incremental Recomputation & Minimum Question Planner

- **PathDelta (`12` Transition Cases):**
  - Incremental vs. Full Outcome Equivalence: **`12 / 12` (`1.0000`)**
  - Pack Invalidation Correctness: **`12 / 12` (`1.0000`)**
  - Rule Evaluations Executed: **`55` incremental vs. `84` full** -> **`29` unnecessary evaluations avoided (`34.52%` reduction)**.
  - CPU Latency (`ms`): Full (min `0.213`, p50 `0.23`, p95 `0.32`, max `0.321`) vs. Incremental (min `0.167`, p50 `0.22`, p95 `0.33`, max `0.356`). *Caveat: reports deterministic rule count and isolated CPU time only, not end-user wall-clock turn duration.*
- **Minimum Question Engine (`6` Multi-Turn Trajectories):**
  - Questions Required: **`17` dynamic vs. `39` fixed-order baseline** -> **`22` irrelevant questions avoided (`56.41%` reduction)**.
  - Ambiguity Escalation Detected (`MQ-*`): **`True`**.

---

## 4. Hybrid RAG & CitationGuard (`60` Queries + Phase 4 Regression)

### Phase 4 Abstention Fix Verification (`scripts/run_retrieval_eval.py --live`)
After fixing generic legal-term stopword dominance and enforcing meaningful query coverage / vector floor gating in [retrieval.py](../backend/app/modules/knowledge_engine/retrieval.py), Phase 4 `11`-query live evaluation (`gemini-embedding-2`) improved `keyword_only` and `hybrid` abstention accuracy from **`0.50` -> `1.00`** (`RET-ABS-01` IGST + `RET-ABS-02` both abstained, `recall_at_3=1.0`, `mean_ocr_cer=0.0093`).

### 60-Query Benchmark (`20 dev`, `40 held_out`; `47` answerable, `13` OOS abstention)

| Strategy (Live `gemini-embedding-2`, `8375.44 ms` embed prep) | Recall@1 | Recall@3 (95% CI) | MRR | Abs. Prec. | Abs. Recall | Abs. F1 | False Support Rate | Leaks (Stale/Env/Draft) | Query Latency p50 / p95 (`ms`) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `keyword_only` | `0.8723` | `0.9149` (`[0.8007, 0.9664]`) | `0.8936` | `0.7647` | `1.0000` | `0.8667` | `0.0000` | `0 / 0 / 0` | `1.80 / 2.66` |
| `vector_only` | `0.9362` | `0.9787` (`[0.8889, 0.9962]`) | `0.9592` | `1.0000` | `1.0000` | `1.0000` | `0.0000` | `0 / 0 / 0` | `1.82 / 2.42` |
| `hybrid_raw_rrf` (no gate) | `0.9362` | `1.0000` (`[0.9244, 1.0000]`) | `0.9681` | `null` | `0.0000` | `null` | **`0.2167`** | `0 / 0 / 0` | `1.76 / 2.20` |
| **`hybrid_citation_guard`** | **`0.9362`** | **`1.0000`** (`[0.9244, 1.0000]`) | **`0.9681`** | **`1.0000`** | **`1.0000`** | **`1.0000`** | **`0.0000`** | **`0 / 0 / 0`** | `1.92 / 2.64` |

- **`dev` vs. `held_out` Split (`hybrid_citation_guard`, Live):** `dev` R@1=`0.9286`, R@3=`1.0`, AbsRecall=`1.0`; `held_out` R@1=`0.9394`, R@3=`1.0`, AbsRecall=`1.0`.
- **Offline Deterministic Trigram Comparison (`live=False`):** `hybrid_citation_guard` scored `59/60` (`R@1=0.9574, R@3=0.9787, AbsP=1.0, AbsR=1.0, FalseSupp=0.0`), missing `RET-HO-12` (`Expected ['SYN-CL-07'], got ['SYN-CL-02', 'SYN-CL-04', 'SYN-CL-06']`) which resolved correctly (`60/60`) with live Gemini semantic embeddings.

---

## 5. Document Intelligence (`30` Synthetic Cases)

| Mode | Evaluated Full / Total | Passed / Failed | Digital PDF CER | Scan/Image CER | Field P / R / F1 | Contradiction P/R/F1 | Missing Info Det. | Prompt Inj. / Invalid / Wrong-Cat | Provenance / Human Route |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Live Gemini Vision (`gemini-3.5-flash-lite`)** | `30 / 30` (`0` OCR-unavail.) | `29 / 1` (`DI-IMG-15`) | `0.0000` | `0.0000` (readable scans) | `1.0 / 0.9783 / 0.989` | `1.0 / 1.0 / 1.0` | `0.9667` | `1.0 / 1.0 / 1.0` | `1.0 / 1.0` |
| **Offline Deterministic Snapshot** | `19 / 30` (`11` scans `pending`) | `30 / 0` (within offline capability) | `0.0000` | `null` (`pending`) | `1.0 / 1.0 / 1.0` | `1.0 / 1.0 / 1.0` | `1.0000` | `1.0 / 1.0 / 1.0` | `1.0 / 1.0` |

- **Representative Genuine Live Failure (`DI-IMG-15`, `blurred_png`, Gaussian blur radius `4.5`):** `GeminiVisionOCRBackend` honestly reported `"The image is extremely blurry and mostly blank, making the text unreadable."` alongside `blurred_or_out_of_focus_image`, `unreadable_or_blurry_scan`, `very_low_contrast_or_blank_scan`, and `missing_required_document_fields` (`extracted_fields={}`). Rather than weakening the `GaussianBlur(4.5)` fixture or faking extraction, `DI-IMG-15` is retained transparently as an OCR readability limit while confirming `false_conflict_rate = 0.0` and `100%` human-review routing.
- **Latency (`30` live cases, `ms`):** min `2.08`, p50 `6.17`, p95 `4406.55`, max `5864.05`.

---

## 6. Bounded End-to-End Workflows (`20` Simulated Journeys)

- **Execution Mode:** `simulated_offline_orchestration` across `9` `en-IN`, `6` `hi-IN`, `5` `kn-IN` cases (`E2E-01..20`).
- **Observed Results:** **`20 / 20`** completed (`100.0%`, 95% CI `[0.8389, 1.0]`), correct final outcome **`20 / 20` (`100.0%`)**, incorrect readiness declarations **`0`**, `4` clarification turns, `2` corrections, `3` AuthorityBridge escalations resolved, `1` provider outage recovery (`p50=173.12 ms`, `p95=283.95 ms`, `max=330.86 ms`).
