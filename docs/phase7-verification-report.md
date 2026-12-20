# RegReady AI — Phase 7 Verification Report

**Project:** RegReady AI (`SYNTHETIC-MSME-REG-2026`, `ORGANIZER_JOURNEY_CONFIRMED=false`)  
**Phase Status:** **Engineering & Synthetic/Live Provider Benchmarks Verified; Consenting Human Voice Cohort Pending (`0` recordings)**  
**Database Migrations:** `0001`–`0009` preserved unmodified (zero Phase 7 schema mutations; reused `evaluation_runs` & `evaluation_case_results` from `0001`/`0002`/`0004`).

---

## 1. Automated Verification Summary

| Check | Exact Scope & Command | Observed Result |
| :--- | :--- | :--- |
| **Ruff Lint** | `ruff check app tests scripts` | **`All checks passed!`** (`0` errors) |
| **Offline Pytest Suite** | `pytest tests --ignore=tests/live --ignore=tests/db_integration -q` | **`123 passed, 1 warning in 23.01s`** (includes `test_phase7_evaluation_harness.py`) |
| **Frontend Typecheck & Vite Build** | `npm run typecheck; npm run build` | **`✓ built in 3.87s`** (`dist/assets/index-DYt7QxNs.js 406.43 kB`) |
| **Playwright Desktop & Mobile E2E** | `npx playwright test --reporter=list` | **`28 passed (1.0m)`** (`14` Desktop Chromium + `14` Pixel 7 Mobile Chromium, incl. `phase7.spec.ts`) |
| **Docker Compose Validation** | `docker compose config -q` | **Exit code `0`** |
| **Live Phase 7 Integration & DB Persistence** | `pytest tests/live/test_phase7_live.py -v -s` (`regready-ai`) | **`1 passed in 69.61s`** (live `gemini-embedding-2` + `GeminiVisionOCRBackend` + persisted `249` cases + cross-role RLS) |
| **Full Live Suite (Host Clock Caveat)** | `pytest tests/live -v -s` (`17` live tests) | **`13 passed, 4 failed in 308.48s`** (see Section 2 for host Windows UTC 5h30m skew causing `HTTP 401` on 4 HTTP JWT tests) |
| **Isolated PG17 + `pgvector` CI (`postgres-17-migration-verify`)** | `.github/workflows/ci.yml` on commit `3153584f137cf79cc540f5b49ca749491d942d16` ([CI Run #40](https://github.com/akashbha/RegReady-AI/actions/runs/50634617062)) | **`3/3` jobs passed** (`backend-verify`, `frontend-verify`, `postgres-17-migration-verify`: **`19/19`** PG17 tests passed incl. `test_postgres17_phase7_evaluation_runs.py` with `sslmode=verify-full`) |

---

## 2. Live Suite Diagnostic (`13 passed, 4 failed`)

All non-JWT and direct-service live tests passed (`13/13`), including all 4 live Sarvam/Gemini voice tests, both Stage C RAG/DocIntel live tests, Phase 5 SourceVault/CitationGuard & reviewer disposition tests, both Stage A private Storage tests, Stage A RLS/pool reuse & private bucket probes, and `test_phase7_live_rag_docintel_and_postgres_eval_persistence`.

The 4 failures (`test_phase5_live_langgraph_restart_abstention_and_pdf_storage`, `test_phase6_live_authority_bridge_end_to_end_and_restart`, `test_step7_real_supabase_es256_jwt_claims_and_rejections`, `test_step8_and_step9_persistent_api_isolation_reviewer_and_real_server_restart`) returned `HTTP 401: Invalid or expired authentication token.` due strictly to a **5-hour-30-minute host Windows UTC clock discrepancy** observed during the run:
- Host Python UTC: `2026-12-20T08:29:36.359776+00:00`
- Remote Supabase Server Header: `Sun, 20 Dec 2026 13:59:37 GMT`
- `w32time` Windows Time service could not be started without Administrator UAC privileges.

Per security rules, PyJWT `iat`/`exp` validation and `leeway=10s` were **not weakened or bypassed**. Clicking Windows **Settings -> Time & language -> Date & time -> Sync now** restores UTC alignment so those 4 JWT tests can execute normally.

---

## 3. Production Fixes Verified During Phase 7

1. **Hybrid RAG Abstention Gate (`0.50 -> 1.00`):** Fixed generic legal-term stopword dominance and enforced meaningful query coverage (`0.18`) + `vector_only` (`0.48`) / joint hybrid floors in [retrieval.py](../backend/app/modules/knowledge_engine/retrieval.py). Eliminated false support (`0.2167` un-gated `hybrid_raw_rrf` -> `0.0000` gated `hybrid_citation_guard`) with `0` stale, cross-environment, or draft leaks across all 60 queries.
2. **Spoken Date Extraction (`6/6` vs `0/6` Baseline):** Added optional `operations_start_date` and multilingual spoken-date normalization + mid-sentence correction support in `number_normalizer.py` and `doc_intel/extractor.py`.
3. **AuthorityBridge Superseded Citation Check (`ADV-36`):** Tightened `resolve_escalation()` in `app/services/__init__.py` so explicit `cited_source_ids` always reject non-active, superseded, or wrong-environment sources regardless of outcome.
4. **LangGraph Non-Resumable Checkpoint Guard (`ADV-40`):** Tightened `resume_workflow()` in `langgraph_workflow.py` to raise `DomainValidationError("checkpoint_not_resumable")` if a checkpoint is failed or not in an awaiting state.
5. **Evaluation RBAC & Real DB Persistence:** Replaced empty `/api/v1/evaluation/runs` placeholder with PostgreSQL `evaluation_runs` + `evaluation_case_results` persistence, `403` isolation for applicants, safe unauthenticated public notice preserving Phase 1 checks, `admin`/`reviewer` JSON & CSV exports, `admin`-only execution, and upgraded [EvaluationDashboardPage.tsx](../frontend/src/pages/EvaluationDashboardPage.tsx).

---

## 4. Honest Gaps & Limitations Tracked

1. **Human-Recorded Voice Evaluation Pending (`0` recordings):** `human_recorded` remains `pending_consenting_speakers`. Consent kit and `collect_human_voice_sample.py` are ready; no TTS or synthetic audio was labeled as human speech.
2. **Extreme Scan Blur Limitation (`DI-IMG-15`):** Gaussian blur `radius=4.5` produced an honest unreadable-image response from `GeminiVisionOCRBackend` (`missing_required_document_fields`, `false_conflict_rate=0.0`, `human_review_routing_rate=1.0`). Retained un-altered (`29/30` live DocIntel cases passed).
3. **Live Voice Provider Transient 503s (`3/20`):** Preserved Phase 3 first-attempt Gemini HTTP 503 errors (`VB-KN-01`, `VB-KN-08`, `VB-HI-12`) yielding `85%` first-attempt completion (`17/17` accuracy on completed turns).
4. **Provider Billing Invoice USD:** Actual USD billed invoices are unavailable via runtime APIs (`actual_billed_cost_usd: null`); directly observed token counts (`22,347` tokens) are reported instead.
5. **E2E Orchestration Cohort:** The `20`-journey E2E suite executes via `simulated_offline_orchestration` (`20/20`), complementing the separate Playwright (`28`) and live PostgreSQL integration tests.
6. **Organizer Journey Unconfirmed:** `ORGANIZER_JOURNEY_CONFIRMED=false`; Phase 8 (deployment) has not been started.
