# RegReady AI — Phase 7 Verification Report

**Project:** RegReady AI (`SYNTHETIC-MSME-REG-2026`, `ORGANIZER_JOURNEY_CONFIRMED=false`)  
**Phase Status:** **Engineering & Synthetic/Live Provider Benchmarks Verified; Consenting Human Voice Cohort Pending (`0` recordings)**  
**Database Migrations:** `0001`–`0009` preserved unmodified (zero Phase 7 schema mutations; reused `evaluation_runs` & `evaluation_case_results` from `0001`/`0002`/`0004`).

---

## 1. Automated Verification Summary

| Check | Exact Scope & Command | Observed Result |
| :--- | :--- | :--- |
| **Ruff Lint** | `ruff check app tests scripts` | **`All checks passed!`** (`0` errors) |
| **Offline Pytest Suite** | `pytest tests --ignore=tests/live --ignore=tests/db_integration -q` | **`125 passed, 1 warning in 26.61s`** (includes human voice evaluator, consent/path/duplicate/overlap guards, bounded retry & artifact tests) |
| **Frontend Typecheck & Vite Build** | `npm run typecheck; npm run build` | **`✓ built in 3.89s`** (`dist/assets/index-Ce7UiQ8-.js 407.89 kB`) |
| **Playwright Desktop & Mobile E2E** | `npx playwright test --reporter=list` | **`28 passed (59.8s)`** (`14` Desktop Chromium + `14` Pixel 7 Mobile Chromium, incl. `phase7.spec.ts`) |
| **Docker Compose Validation** | `docker compose config -q` | **Exit code `0`** |
| **Latest Unified Live Run (`6536f73e`)** | `run_phase7_evaluation.py --live --persist-db` | **`244 / 249` passed**, `0` provider rate limits (`3` preserved Phase 3 `503`s, `DI-IMG-15` blur, `DI-INJ-30` missing sector in OCR) |
| **Isolated Gemini 55-Scenario (`333c4f3e`)** | `run_phase7_evaluation.py --live --suites regulatory` | **`55 / 55` completed** (`63.64%` pathway, `65.45%` readiness, **`14/55` = `25.45%` unsafe ready**) |
| **Independent DocIntel 30-Case (`89ecdf43`)** | `run_phase7_evaluation.py --live --suites docintel` | **`29 / 30` passed** (`0` provider errors, `0` incorrect acceptances, `DI-IMG-15` preserved) |
| **4 Re-Run JWT Live Tests (Post-Clock Sync)** | `test_phase5_live`, `test_phase6_live`, `test_step7`, `test_step8_and_step9` | **`4 passed in 406.22s`** (host UTC skew `0.54s` vs Supabase) |
| **Uninterrupted Full Live Suite (Post-Clock Sync)** | `pytest tests/live -v -s` (`17` live tests) | **`17 passed in 613.76s (0:10:13)`** (historical pre-sync run: `13 passed, 4 failed` preserved in Section 2) |
| **Isolated PG17 + `pgvector` CI (`postgres-17-migration-verify`)** | `.github/workflows/ci.yml` on commit `3153584f137cf79cc540f5b49ca749491d942d16` ([CI Run #40](https://github.com/akashbha/RegReady-AI/actions/runs/50634617062)) | **`3/3` jobs passed** (`backend-verify`, `frontend-verify`, `postgres-17-migration-verify`: **`19/19`** PG17 tests passed incl. `test_postgres17_phase7_evaluation_runs.py` with `sslmode=verify-full`) |

---

## 2. Live Suite Resolution (`17/17 Passed` Post-Sync; Historical `13/17` Preserved)

After synchronizing the host Windows clock (`Local UTC: 2026-12-21T11:37:58.540424+00:00` vs. Supabase UTC `2026-12-21T11:37:58+00:00`, skew `0.54s`) without modifying JWT signature, `iss`, `aud`, `iat`, `exp`, or `leeway=10s` checks:
- Re-running the 4 previously failed JWT tests passed **`4 / 4` in `406.22s`**.
- Re-running the uninterrupted full 17-test live suite (`pytest tests/live -v -s`) passed **`17 / 17` in `613.76s`**.
- Historical pre-sync evidence (`13 passed, 4 failed` due to `5h30m` host Windows UTC skew) is preserved transparently for audit continuity.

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
