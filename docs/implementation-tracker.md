# RegReady AI — Development Backlog & Implementation Tracker

> **Governance Rule**: A task or phase may ONLY be marked `Verified` after its implementation exists and automated checks/tests have been run and observed passing in this workspace. Unconfigured external services must be explicitly noted.

---

## Phase Tracker Summary

| Phase | Scope | Status | Verification Summary |
|-------|-------|--------|----------------------|
| **Phase 0** | Environment inspection, architecture, RTM, DB schema, source manifest, threat model, design system, backlog | `Verified` | All 7 design/governance documents authored in `docs/` (`2026-12-13`). |
| **Phase 1** | Repo structure, FastAPI backend scaffold, React+TS+Vite+Tailwind+shadcn frontend shell, DB migrations, Docker/CI, initial automated tests | `Verified` | Ruff lint, Pytest (`17 passed`), `tsc` + Vite build, Playwright E2E (`8 passed`), `docker compose config -q`. |
| **Phase 2** | Deterministic rules engine, Business Context versions, Regulatory State Ledger, PathDelta, Minimum Question, EvidenceGraph, Readiness Decision Engine, `SYNTHETIC-MSME-REG-2026`, API & frontend integration | `Verified` | Ruff lint (`All checks passed!`), Pytest (`36 passed in 2.37s`, incl. Hypothesis property tests & 10 scenarios), `tsc` + Vite build (`2.42s`), Playwright E2E (`14 passed` across Desktop Chrome + Pixel 7 mobile), `docker compose config -q` (`exit 0`). Report: [phase2-verification-report.md](file:///d:/EY-Hackathon/docs/phase2-verification-report.md). |
| **Phase 3** | Sarvam STT/TTS adapters (`saaras:v4`, `bulbul:v4-flash`), audio capture/validation, Gemini structured extraction (`gemini-3.5-flash-lite`), Indian number normalizer, confirmation engine, bounded voice orchestration, UI Voice Workspace, benchmark suite | `Verified (TTS & Mocked Complete; Live Human Audio = 0)` | Ruff (`All checks passed!`), Pytest offline (`72 passed in 2.34s`), Live providers (`3 passed in 8.28s`), `tsc` + Vite build (`2.54s`), Playwright E2E (`18 passed in 22.3s` desktop+mobile), 20-sample balanced TTS benchmark (`17/17` completed accuracy, `3` upstream Gemini 503s, `0` human recordings). Report: [phase3-verification-report.md](file:///d:/EY-Hackathon/docs/phase3-verification-report.md). |
| **Phase 2.5 (Stage A)** | Controlled migrations `0001`–`0005`, `regready_app_runtime` (`NOBYPASSRLS`) pooled TLS persistence (`PostgresCaseRepository`), `ES256` JWT `iss`/`aud`/`exp` enforcement, Data API write lockdown, Storage privacy verification, 2-process FastAPI restart survival | `Verified (Storage Object Policies Pending Dashboard SQL)` | Ruff (`All checks passed!`), Pytest offline (`77 passed in 2.57s`), Live tests (`7 passed in 84.32s`: 3 provider + 4 Auth/RLS/Storage/Restart), `tsc` + Vite (`2.88s`), Playwright (`18 passed in 23.1s`). Report: [phase2.5-verification-report.md](file:///d:/EY-Hackathon/docs/phase2.5-verification-report.md). |
| **Phase 4** | Stage B Phase 3 gap closures + Stage C Knowledge Engine ingestion, clause chunking, hybrid retrieval, CitationGuard, DocIntel, Migration `0006` | `Verified (Migration 0006 Applied; 12/12 Live Suite Passed)` | Ruff (`0`), offline Pytest (`104 passed in 7.67s`), Vite/tsc build (`5.04s`), Playwright (`20 passed in 36.7s`), PG17 + `pgvector` CI (`49722253644`: `3/3` runtime tests in `3.99s`), remote `0006` applied (`25` RLS tables), complete live suite (**`12 passed in 254.39s`**). Report: [phase4-verification-report.md](file:///d:/EY-Hackathon/docs/phase4-verification-report.md). |
| **Phase 5** | Full LangGraph `StateGraph` (`interrupt`/`Command`), audio SHA-256 idempotency, CitationGuard + RAG abstention gate, historical PDF safety, pure PyMuPDF watermarked PDFs, interactive `EvidenceGraphViewer`, Migrations `0007` & `0008` applied | `Verified (Migrations 0007 & 0008 Applied; Live Targeted Closure Complete)` | Ruff (`0`), Offline Pytest (`114 passed in 13.62s`), `tsc` + Vite (`2.97s`), Playwright (`24 passed in 38.2s`), PG17 CI `#32` ([`50339190417`](https://github.com/akashbha/RegReady-AI/actions/runs/50339190417): `17/17` PG17 runtime tests under hardened `auth` boundary), `0007` & `0008` applied remotely (`0001`–`0008` `already_applied`), pre-`0008` live suite (`12 passed, 2 failed`), post-`0008` targeted retries (`3/3` passed: SourceVault+RAG+CitationGuard, Reviewer `0008` disposition, Gemini structured extraction). Report: [phase5-verification-report.md](file:///d:/EY-Hackathon/docs/phase5-verification-report.md). |
| **Phase 6** | AuthorityBridge reviewer queue workflow, full Auth/RBAC/RLS enforcement, audit logs, failure recovery, Migration `0009` applied | `Verified (Migration 0009 Applied; 16/16 Live Suite Passed)` | Ruff (`0`), Offline Pytest (`119 passed in 14.90s`), `tsc` + Vite (`9.17s`), Playwright (`26 passed in 58.3s`), PG17 CI `#38` ([`50445020784`](https://github.com/akashbha/RegReady-AI/actions/runs/50445020784): `18/18` PG17 tests passed), remote `0009` applied (`27` RLS tables, `0001`–`0009` `already_applied`), complete live suite (**`16 passed in 537.51s`** incl. `test_phase6_live.py` + two-process Uvicorn restart survival). Report: [phase6-verification-report.md](file:///d:/EY-Hackathon/docs/phase6-verification-report.md). |
| **Phase 7** | Real Evaluation Harness execution, adversarial stress tests, real baseline vs. refined metrics (no fabricated numbers) | `Pending` | Not started |
| **Phase 8** | Deployment documentation, live integration smoke checklist, end-to-end verification | `Pending` | Not started |

---

## Detailed Backlog (Phases 0–8)

### Phase 0: Foundations & Governance (Completed & Verified)
- [x] P0-01..P0-07: Architecture, RTM, DB schema, source manifest, threat model, design system, tracker

### Phase 1: Repository, Scaffolding, Migrations & Baseline Tests (Completed & Verified)
- [x] P1-01..P1-05: Git, Docker/CI, `0001`–`0002` SQL migrations, FastAPI scaffold, React 12-route UI, baseline tests

### Phase 2: Deterministic Rules Engine & Synthetic State Machine (Completed & Verified)
- [x] P2-01: Implement Business Context Manager (`Decimal`/paise precision, float rejection, missing/null/negative/conflicting semantics, immutable versions)
- [x] P2-02: Implement declarative Pydantic Rules Engine (14 operators, nested AND/OR/NOT, 3-valued + `CONFLICT` logic, cycle/invalid-schema rejection, environment isolation)
- [x] P2-03: Implement dependency-based PathDelta recomputation, stale pack invalidation, optimistic `expected_revision` concurrency (`409`), and idempotency
- [x] P2-04: Implement Minimum Question Engine, EvidenceGraph provenance, two-axis Regulatory State Ledger, and Readiness Decision Engine (`7` outcomes + watermark/anti-certification guard)
- [x] P2-05: Define `SYNTHETIC-MSME-REG-2026` journey and all 10 reproducible scenarios (`SCN-01`..`SCN-10`)
- [x] P2-06: Harden SQL migration (`0003_phase2_hardening.sql`), JWKS/publishable-key JWT verification (`security.py`, `config.py`), and expose `/api/v1/cases/*` + `/api/v1/synthetic/*`
- [x] P2-07: Connect frontend routes to live Phase 2 APIs (with speech locked until Phase 3) and pass backend pytest (`36 passed`), Ruff, `tsc`/Vite build, and Playwright E2E (`14 passed`)
- [x] P2-08: Publish Phase 2 specs (`rules-engine-specification.md`, `synthetic-journey-specification.md`, `phase2-test-plan.md`, `phase2-verification-report.md`)

### Phase 3: Genuine Multilingual Voice & LLM Intelligence (Completed & Verified)
- [x] P3-01: Fix Phase 2 pre-voice invariants (same-pathway pack invalidation, scoped idempotency conflicts, missing evidence check, unconditional `/submit` `403` refusal)
- [x] P3-02: Implement Sarvam AI `SarvamSpeechAdapter` (`saaras:v4` STT `codemix`, `bulbul:v4-flash` TTS persona speakers, bounded retries, secret redaction) and backend MIME/magic-byte/RMS audio validation with ephemeral tempdir cleanup
- [x] P3-03: Implement Gemini `ConfigurableLLMAdapter` (`gemini-3.5-flash-lite`), strict `LLMUtteranceAnalysis` Pydantic schema, transcript evidence span validation, prompt-injection screening, and deterministic `number_normalizer.py` (EN/HI/KN/Indic digits + compound words)
- [x] P3-04: Implement `VoiceConfirmationEngine`, `BoundedVoiceOrchestrator` (persisting confirmed state independently of TTS failure), and `/api/v1/cases/{id}/voice/*`, `/candidates/*`, `/conversation`, `/language`, and `/health/providers*` endpoints
- [x] P3-05: Upgrade Voice Workspace UI (`AudioRecorderPanel.tsx`, `VoiceWorkspacePage.tsx`, `LanguagePage.tsx`) with MediaRecorder, Web Audio RMS meter, consent gate, accessible mic controls, candidate fact confirm/edit/reject cards, audio playback/repeat, and text fallback
- [x] P3-06: Author Phase 3 offline tests (`72 passed`), live provider tests (`3 passed`), desktop/mobile Playwright E2E (`18 passed`), 60-utterance benchmark manifest (`20` TTS samples executed), and Phase 3 docs/report

### Phase 2.5 (Stage A): Live Persistence, Least-Privilege DB & Auth/RLS Gate (Verified)
- [x] P25-01: Normalize `DATABASE_URL` formatting, install `psycopg[binary]`, build transactional migration runner (`scripts/db_migrate.py`) with SHA-256 checksums + advisory lock, and apply `0001`–`0005` against `regready-ai`
- [x] P25-02: Provision `regready_app_runtime` (`NOBYPASSRLS`), lock Supabase Data API (`authenticated` `SELECT`-only on workflow tables), scope `can_review_case` to assigned reviewer, and implement fail-closed pooled TLS `PostgresCaseRepository` with `DISCARD ALL` + `is_local=true` JWT claim binding
- [x] P25-03: Enforce Supabase `ES256` JWKS `iss`/`aud`/`exp` (`leeway=10`s), provision 5 isolated fictional test identities, verify live cross-user/reviewer/pool/Data-API/restart survival (`7 passed` live), and document deferred `manual_storage_policies.sql` Dashboard step

### Phase 4 — Stage A Closure, Stage B Audio/Voice & Stage C Knowledge/DocIntel: Verified & Migration `0006` Applied
- [x] P4-STGA: FastAPI-controlled private document Storage (`SupabasePrivateStorageAdapter` + compensating delete + `5–60s` signed URLs + proxy download), `0005` & `sslmode=verify-full` documentation, and live HTTPS Storage tests
- [x] P4-STGB: Real `PyAV`/`ffmpeg 9.0.2` audio decoding across WAV/WebM/OGG/MP3/MP4 (`libopus`, `aac`, `libmp3lame`), ns-precision rule latency telemetry, `17/20` honest benchmark reporting, and consenting human sample manifest (`0` human samples yet)
- [x] P4-STGC-01: SourceVault explicit `INSERT`/`UPDATE` + `FOR UPDATE` lifecycle governance, PyMuPDF clause chunking, scanned PDF detection, Gemini Vision OCR, and `gemini-embedding-2` (`1536`-d, explicit `IS NOT NULL` provenance)
- [x] P4-STGC-02: Hybrid FTS + `pgvector` RRF retriever with abstention, `CitationGuard`, atomic transactional ruleset flagging + pack invalidation, `doc:<evidence_id>` ownership resolution, and DocIntel conflict resolution into `PathDelta`
- [x] P4-STGC-03: Upgraded `/documents`, `/sources`, `/pathway`, `/readiness`, and `/evaluation` views, isolated PostgreSQL 17 + `pgvector` CI (`postgres-17-migration-verify`, run `49722253644`: `3/3` runtime tests), and Retrieval/DocIntel eval runner (`backend/scripts/run_retrieval_eval.py`)
- [x] P4-MIG-0006: Applied [0006_phase4_knowledge_and_docintel.sql](file:///d:/EY-Hackathon/supabase/migrations/0006_phase4_knowledge_and_docintel.sql) (SHA-256 `208ab095af6e86edf9409623dbf027b4509acb530c6188932009a45f99a7ce9d`, `37,960` bytes) to `regready-ai` via `db_migrate.py --apply`, verified live catalog (`25` RLS tables, `63` policies, HNSW/GIN indexes, `13` triggers), and passed complete live `tests/live/` suite (**`12 passed in 254.39s`** after Windows UTC sync)
- [x] P5-01: Built compiled bounded 8-node LangGraph `StateGraph` (`RegReadyWorkflowGraph`) with real `interrupt()`/`Command(resume=...)` and sanitized persistent `RegReadyCheckpointSaver` (`workflow_checkpoints`) supporting pause/resume, reload survival, staleness rejection, idempotency, and provider failure recovery
- [x] P5-02: Extended `StructuredDecisionPack` & built HTML-free multi-page `ReadinessPdfRenderer` (PyMuPDF) stamping `SYNTHETIC PROTOTYPE - NOT FOR OFFICIAL SUBMISSION` on every page across all 3 pack types & `en-IN`/`hi-IN`/`kn-IN`, backed by private `readiness-artifacts` storage & SHA-256 download proxy
- [x] P5-03: Built interactive forest-green & ivory `EvidenceGraphViewer` (SVG DAG + accessible list view, provenance panel, PathDelta filter, missing/conflict indicators), wired `/workflow/*` & PDF download UI controls across routes, staged Migration `0007`, and passed `110` offline pytest + `24` desktop/mobile Playwright + `12` live remote tests
- [x] P6-01: Implemented bounded `AuthorityBridgeEngine` lifecycle (`open -> in_review -> returned_to_user -> resolved -> admin reopen`), sanitized `EscalationDossierPacket`, authority/certification boundary guards, and non-overridable deterministic unmet-rule enforcement
- [x] P6-02: Implemented AuthorityBridge service workflows & API endpoints (`/api/v1/reviewer/queue`, `/api/v1/reviewer/cases/{case_id}`, `/escalations/request`, `/assign`, `/start-review`, `/request-clarification`, `/respond`, `/evidence-review`, `/resolve`, `/reopen`) with strict `extra="forbid"`, optimistic `case_revision` guards, scoped idempotency, and `PostgresCaseRepository` persistence
- [x] P6-03: Upgraded [ReviewerWorkspacePage.tsx](file:///d:/EY-Hackathon/frontend/src/pages/ReviewerWorkspacePage.tsx) and [EscalationPage.tsx](file:///d:/EY-Hackathon/frontend/src/pages/EscalationPage.tsx) (`en-IN`/`hi-IN`/`kn-IN`, clarification forms, document upload/disposition, `EvidenceGraphViewer`, SourceVault citation resolution, and watermarked dossier PDF controls)
- [x] P6-MIG-0009: Applied [0009_phase6_authority_bridge_decisions.sql](file:///d:/EY-Hackathon/supabase/migrations/0009_phase6_authority_bridge_decisions.sql) (SHA-256 `07063488f02cb8c64a7fada14fa607be97498a168cfb94bfe7f61df41684a53f`, `19,799` bytes) to `regready-ai` after CI Run `#38` (`50445020784`, commit `4e0508067e958a846562eca86dac6a30918745e6`, `18/18` PG17 tests passed); verified `27` RLS-enabled public tables, `regready_app_runtime` privileges/triggers/indexes, `0001`–`0009` `already_applied`, two-process Uvicorn restart survival, and complete live regression suite (**`16 passed in 537.51s`**)
- [ ] Phase 7: Real Evaluation Harness execution with human-recorded speaker utterances & adversarial stress suite
- [ ] Phase 8: Final deployment docs & live E2E verification

---

## Known Unresolved Issues & Blockers (Phase 4 Exit)
1. **Organizer-Prescribed Journey Pending**: Exact official Indian MSME regulatory pathway and primary sources remain unconfirmed (`ORGANIZER_JOURNEY_CONFIRMED=false`); `SYNTHETIC-MSME-REG-2026` fixtures are isolated to dev/test.
2. **Remote TLS CA Configuration**: Remote `SUPABASE_PG_SSLROOTCERT` (`prod-ca-2021.crt`) is not configured locally (`sslmode=require` active remotely; `sslmode=verify-full` verified in PG17 CI). Windows UTC clock skew has been resolved (`0`s delta against Supabase UTC).
3. **Human Speaker Recordings = 0**: Only consenting human recordings are permitted; human voice evaluation remains `pending_consenting_speakers`.
4. **Local Binary Dependencies**: `tesseract` traineddata (`eng`/`hin`/`kan`), `supabase` CLI, `psql`, and Docker Desktop engine remain absent locally; isolated PostgreSQL 17 verification executed in GitHub Actions `postgres-17-migration-verify`, OCR uses `GeminiVisionOCRBackend`, and audio decoding uses `PyAV` (`ffmpeg 9.0.2`).
5. **Signed URL Post-Revocation Window**: Pre-issued signed download URLs remain valid for their bounded `5–60s` expiry until TTL elapses; mitigated by keeping default TTL at `30s` and using `/files/{doc_id}/download` proxy when instant revocation matters.
