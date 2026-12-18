# RegReady AI — Phase 5 Test Plan

---

## 1. Automated Verification Matrix

| Suite | Location | Scope Verified |
|-------|----------|----------------|
| **Migration & Static Schema Checks** | `backend/tests/test_sql_migrations.py`, `test_db_preflight.py` | Verifies `0001`–`0006` unmodified digests + `0007` (`18838fe6da8c4dbcdde7dc2323e002cb96ddd14d0df3605e8298df65cd60c120`) + `0008` (`e94f29874b5c3bab96b3c190cf64272568e62183d7883db401156f76700edd61`), explicit `IS NOT NULL` and all-NULL-or-all-complete constraints, `enforce_workflow_checkpoint_integrity()`, `public.current_auth_uid()` revocation/scope, RLS policies, and immutability triggers. |
| **Offline LangGraph & PDF Suite** | `backend/tests/test_phase5_langgraph_and_pdf.py` | Real compiled `StateGraph` voice/text intake -> `interrupt()` -> `Command(resume=...)`, unconfirmed candidate isolation, simulated FastAPI restart checkpoint recovery, external mutation staleness detection & refusal, conflicting idempotency `409` + clean replay, Gemini `503` / Sarvam TTS `503` graceful recovery, cross-user checkpoint & PDF `403/404` isolation, multi-page PyMuPDF text extraction + visual pixmap checks across `en-IN`/`hi-IN`/`kn-IN` and all 3 pack variants, PathDelta pack invalidation, security boundary refusals (`/submit`, prompt injection), and all 10 synthetic scenarios + non-dangling EvidenceGraph edges. |
| **Isolated PostgreSQL 17 + `pgvector` CI** | `backend/tests/db_integration/test_postgres17_0007_phase5.py` (via `.github/workflows/ci.yml`) | Fresh `0001..0007` and upgrade `0001..0005 -> seed -> 0006 -> 0007` under `sslmode=verify-full`, live `workflow_checkpoints` persistence across fresh `RegReadyWorkflowGraph` instances, Applicant B RLS `0`-row isolation, `artifact_sha256` overwrite trigger rejection (`psycopg.Error`), and post-mutation staleness detection. |
| **Frontend Typecheck & Production Build** | `frontend/npm run typecheck`, `npm run build` | TypeScript strict check + Vite bundle verification for `EvidenceGraphViewer`, `ReadinessReportPage`, `RegulatoryPathwayPage`, `VoiceWorkspacePage`, and `EscalationPage`. |
| **Desktop & Mobile Playwright E2E** | `frontend/tests/phase5.spec.ts` | End-to-end EvidenceGraph node inspection & accessible list toggle, PathDelta filtering, real binary `.pdf` download (`%PDF-`) + reload persistence, invalidated historical pack banner, Escalation Summary PDF generation/download, and recoverable unconfigured-LLM workflow state across `Desktop Chrome` and `Pixel 7`. |
