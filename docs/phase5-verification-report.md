# RegReady AI — Phase 5 Bounded LangGraph, Downloadable PDF & EvidenceGraph Verification Report

> **Date**: `2026-12-18`  
> **Project**: `RegReady AI` — EY Techathon 7.0 ("AI for Every Business")  
> **Active Environment**: `SYNTHETIC-MSME-REG-2026` (`ORGANIZER_JOURNEY_CONFIRMED = false`, zero real regulations invented)  
> **Migration Status**: **APPLIED REMOTELY (`0007`) — LIVE SOURCEVAULT BLOCKED ON PRE-EXISTING `0006` `auth.uid()` TRIGGER PRIVILEGE** — [0007_phase5_langgraph_checkpoints_and_pdf_artifacts.sql](file:///d:/EY-Hackathon/supabase/migrations/0007_phase5_langgraph_checkpoints_and_pdf_artifacts.sql) (`10,397` bytes, SHA-256 `18838fe6da8c4dbcdde7dc2323e002cb96ddd14d0df3605e8298df65cd60c120`) was applied to `regready-ai` via `scripts/db_migrate.py --apply` after `0001`–`0006` were confirmed `already_applied`. Live Phase 5 LangGraph/restart/abstention/PDF Storage controls passed; live SourceVault status transitions hit a pre-existing `0006` `permission denied for schema auth` trigger gap under `regready_app_runtime` and were halted pending Corrective Migration `0008` approval. Phase 6 has not started.

---

## 1. Phase 5 Functionality Implemented & Verified

1. **Genuine Compiled LangGraph Workflow (`RegReadyWorkflowGraph`)**:
   - Implemented in [langgraph_workflow.py](file:///d:/EY-Hackathon/backend/app/orchestration/langgraph_workflow.py) using `langgraph.graph.StateGraph(RegReadyGraphState)` (`langgraph==0.6.11`, `langgraph-checkpoint==3.0.1`).
   - Executes the bounded pipeline: `ingest_input -> transcribe_if_audio -> extract_candidate_facts -> check_critical_confirmation -> retrieve_grounded_citations -> evaluate_deterministic_rules -> decide_next_step -> persist_checkpoint`, with post-checkpoint `_try_tts()` isolation so Sarvam TTS failures never roll back confirmed case state.
   - Uses real `langgraph.types.interrupt(...)` and `Command(resume=...)` across `/api/v1/cases/{case_id}/workflow/turn`, `/workflow/text-turn`, `/workflow/resume`, and `/workflow/state` (`backend/app/api/v1/workflow.py`).
   - Supports English (`en-IN`), Hindi (`hi-IN`), Kannada (`kn-IN`), code-mixed utterances, text fallback, idempotent turn/resume replay without clobbering paused checkpoints (`409` on conflicting payload reuse), `503`/provider recoverable error preservation, and prompt-injection/official-approval boundary refusals.
2. **Persistent Sanitized Workflow Checkpointer (`RegReadyCheckpointSaver`)**:
   - Implemented in [checkpointer.py](file:///d:/EY-Hackathon/backend/app/orchestration/checkpointer.py) extending `BaseCheckpointSaver`.
   - Strips transient audio bytes (`_TRANSIENT_AUDIO` popped in `finally`), bearer JWTs, API keys, and DSNs prior to checkpoint storage.
   - Supports `public.workflow_checkpoints` (when `0007` is present via `regready_app_runtime` RLS transactions) cleanly while remaining backward-compatible with `0006`-only live environments; automatically flags `stale = true` and refuses stale `resume_workflow()` calls whenever `case_revision` or `ruleset_version` advances externally.
3. **Extended `StructuredDecisionPack` & Pure Native PyMuPDF Artifacts**:
   - Extended [readiness_pack/__init__.py](file:///d:/EY-Hackathon/backend/app/modules/readiness_pack/__init__.py) and implemented [pdf_renderer.py](file:///d:/EY-Hackathon/backend/app/modules/readiness_pack/pdf_renderer.py) (`pymupdf==1.28.2`, HTML-free vector/text drawing with zero external asset loading).
   - Generates multi-page text-selectable PDFs for `readiness_report`, `mock_application` (`is_complete_mock_package = true`), and `escalation_dossier`, stamping `SYNTHETIC PROTOTYPE - NOT FOR OFFICIAL SUBMISSION` and `CURRENT` or red `HISTORICAL / INVALIDATED` + `Page N of M` on every page.
   - Stores artifacts privately in `readiness-artifacts` under `{owner_uuid}/{case_uuid}/{pack_uuid}/{filename}.pdf` via `/cases/{id}/readiness/{pack_id}/pdf`, `/pdf/download` (verifying owner/assigned reviewer + prefix + SHA-256), and `/pdf/download-url` (`5–60s`), with compensating `delete_object()` cleanup on DB failure.
4. **Interactive EvidenceGraph & Frontend Integration**:
   - Built [EvidenceGraphViewer.tsx](file:///d:/EY-Hackathon/frontend/src/components/EvidenceGraphViewer.tsx) in calm forest-green & ivory SVG layered DAG + keyboard/accessible list view with node provenance inspection, missing/conflict red indicators, PathDelta change filter, and requirement/node-type filters.
   - Updated `VoiceWorkspacePage.tsx`, `RegulatoryPathwayPage.tsx`, `ReadinessReportPage.tsx`, `EscalationPage.tsx`, `AppStateContext.tsx`, and `api.ts`.

---

## 2. Observed Verification Results

| Check | Exact Command / Target | Observed Result |
|---|---|---|
| **Backend Lint (`ruff`)** | `cd d:\EY-Hackathon\backend; .\.venv\Scripts\ruff check app tests scripts` | **Passed (`All checks passed!`)** |
| **Offline Backend Suite (`pytest`)** | `cd d:\EY-Hackathon\backend; .\.venv\Scripts\pytest tests --ignore=tests/live --ignore=tests/db_integration -v` | **`113 passed` in `8.55s`** (Zero failures; includes audio SHA-256 idempotency `409`, genuine Hybrid/Keyword retrieval + `CitationGuard` + missing-source abstention, invalidated PDF refusal/`?historical=true`, cross-case/wrong-bucket rejection, and hardened `0007` checks) |
| **PDF Visual & Text Verification** | Rendered `SCN-01` (`en-IN`), `SCN-02` (`hi-IN`), `SCN-08` (`kn-IN`) PDFs via PyMuPDF `get_pixmap(dpi=120)` + PNG inspection | **Verified**: Each rendered multi-page (`2` pages, `992x1404` px) with `SYNTHETIC PROTOTYPE` watermark extracted cleanly on every page and visual PNG pages inspected |
| **Frontend Typecheck & Vite Build** | `cd d:\EY-Hackathon\frontend; npm run typecheck; npm run build` | **Passed (`0` TypeScript errors; `dist/` built in `2.97s`)** |
| **Desktop & Mobile Playwright E2E** | `cd d:\EY-Hackathon\frontend; npx playwright test` | **`24 passed` in `38.2s`** (`12` specs x `desktop-chromium` & `Pixel 7` mobile: `phase1`–`phase5`, including interactive EvidenceGraph node inspection, accessible list toggle, PathDelta filter, real `.pdf` binary `%PDF-` download + reload survival, invalidated historical pack banner, Escalation PDF, and unconfigured-LLM recoverable checkpoint state) |
| **Docker Compose Validation** | `cd d:\EY-Hackathon; docker compose config -q` | **Passed (`exit 0`)** |
| **Live Remote Suite (`0007` + Sarvam + Gemini)** | `cd d:\EY-Hackathon\backend; .\.venv\Scripts\pytest tests/live -v` | **`12 passed, 2 failed` in `270.75s` (`0:04:30`)** — `test_phase5_live_langgraph_restart_abstention_and_pdf_storage`, `test_live_section6_integrated_stage_c_demonstration`, Stage A (`6/6`), Sarvam TTS/STT, Stage B, and pooler probe all **PASSED**. **Failures**: (1) `test_phase5_live_sourcevault_and_hybrid_rag_citation_guard` failed at `review_source()` with `psycopg.errors.InsufficientPrivilege: permission denied for schema auth` inside `0006` trigger `enforce_regulatory_source_governance()`; (2) `test_live_gemini_structured_extraction` hit upstream `gemini-3.5-flash-lite` `HTTP 503 UNAVAILABLE`. |
| **Remote Migration Apply & Catalog Verify** | `cd d:\EY-Hackathon\backend; .\.venv\Scripts\python scripts\db_migrate.py --apply` & `--dry-run` | **`0001`–`0007` `already_applied` (`0007` SHA-256: `18838fe6da8c4dbcdde7dc2323e002cb96ddd14d0df3605e8298df65cd60c120`)** — `26` public tables verified, `workflow_checkpoints` & `readiness_packs` RLS active, triggers & `chk_readiness_packs_artifact_completeness` null guards verified on live `regready-ai`. |
| **Isolated PostgreSQL 17 + `pgvector` CI (`0007`)** | GitHub Actions `#28` [`50330739120`](https://github.com/akashbha/RegReady-AI/actions/runs/50330739120) (`5fc4082c`) | **All 3 CI Jobs Passed (`backend-verify`, `frontend-verify`, `postgres-17-migration-verify`)**: Fresh `0001..0007` and Upgrade `0001..0005 -> seed -> 0006 -> 0007` under `sslmode=verify-full`; PG17 runtime tests **`15 passed`** (including all 11 parameterized empty/valid/single-NULL artifact-completeness cases, genuine `interrupt()` -> restart `Command(resume=...)`, trigger rejections, and RLS isolation). |

---

## 3. Remaining Limitations & Blocker Summary

1. **Live SourceVault / DocIntel Reviewer Trigger Privilege Gap (Migration `0006`)**: Live remote testing against `regready-ai` exposed that `public.enforce_regulatory_source_governance()` and `public.preserve_document_extraction_provenance()` (defined in already-applied Migration `0006`) are `SECURITY INVOKER` (`prosecdef = false`) while calling `auth.uid()`, whereas on managed Supabase the `regready_app_runtime` role does not hold `USAGE ON SCHEMA auth` (schema owned by `supabase_admin`). All `0002`/`0004`/`0006` helpers (`owns_case`, `can_review_case`, `current_user_role`, `flag_ruleset_source_impact`, `has_historical_source_access`) use `SECURITY DEFINER`. Additionally, disposable PG17 CI (`tests/db_integration/supabase_compat_bootstrap.sql:25`) granted `USAGE ON SCHEMA auth TO PUBLIC`, masking this gap in CI. Per governance rules, no unapproved Migration `0008` was applied remotely; closing live SourceVault activation & `CitationGuard` requires user approval for a corrective Migration `0008` (`ALTER FUNCTION ... SECURITY DEFINER`) and tightening CI bootstrap parity.
2. **Transient Upstream LLM Availability**: Live `test_live_gemini_structured_extraction` experienced an upstream `HTTP 503 UNAVAILABLE` capacity spike on `gemini-3.5-flash-lite`.
3. **Localized Indic Font Shaping & Host Tooling**: Pure PyMuPDF text insertion embeds optional subsetted system Unicode fonts (`Nirmala.ttc`/`NotoSans`/`DejaVuSans`) for localized headers while complex Indic conjunct shaping remains simpler than HarfBuzz layout; `ORGANIZER_JOURNEY_CONFIRMED = false`; human speaker recordings remain `0`; local PostgreSQL client TLS uses `sslmode=require` while `verify-full` runs in PG17 CI.
