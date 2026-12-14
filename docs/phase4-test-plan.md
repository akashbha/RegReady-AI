# RegReady AI — Phase 4 Stage C Test Plan

> **Scope**: Offline deterministic unit/API suites, Opt-in Live HTTPS integration checks (`443`), Retrieval & DocIntel evaluation harness, and Desktop Chrome + Pixel 7 Mobile Playwright E2E.

---

## 1. Test Layers & Separation Policy

- **Offline Unit & Integration (`pytest tests --ignore=tests/live`)**: Zero external API calls or DB connections; tests fail-closed security,SourceVault contracts, PyMuPDF/Pillow image checks, dimension guards, RRF parity, CitationGuard, and DocIntel conflict workflows.
- **Live HTTPS (`pytest tests/live -k "not with_postgres_roles"`)**: Exercises genuine Sarvam STT/TTS, PyAV WebM/Opus decoding, Gemini `gemini-3.5-flash-lite` + Vision OCR + `gemini-embedding-2` (`1536`-d), and Supabase private Storage (`msme-documents`) over TLS `443`.
- **PostgreSQL Pooler (`5432`) Auth/Migration Suite (`tests/live/test_stage_a_storage_live.py` & `test_stage_a_supabase_persistence.py`)**: Isolated from HTTPS live checks and skipped/reported transparently when port `5432` is network-blocked; remote `0006` migration remains strictly gated behind user approval.
- **Frontend E2E (`frontend/tests/phase4.spec.ts`)**: Runs on Chromium Desktop and Pixel 7 Mobile viewports against fastAPI memory repository cleanly.

---

## 2. Coverage Matrix

| Area | Test File(s) | Key Assertions |
|---|---|---|
| SourceVault governance & RBAC | `test_knowledge_engine_and_citguard.py` | Applicant `403`, duplicate hash/version `422`, draft->reviewed->active sequence, official/synthetic isolation |
| PyMuPDF clause chunking & scanned PDF handling | `test_knowledge_engine_and_citguard.py` | Preserves tables/thresholds/exceptions, honest failure on blank/scanned page when OCR absent |
| Embedding dimensions | `test_knowledge_engine_and_citguard.py` | Rejects `768`-d, `NaN`, zero-norm without padding or truncating |
| Hybrid retrieval & abstention | `test_knowledge_engine_and_citguard.py`, `run_retrieval_eval.py` | Filters superseded/future/external-research docs, preserves EN/HI/KN numbers, abstains below cutoff |
| CitationGuard | `test_knowledge_engine_and_citguard.py` | Drops invented IDs, wrong page numbers, ungrounded spans; detects contradictory active threshold clauses |
| DocIntel quality, security & conflict PathDelta | `test_docintel_and_voice_conflict.py` | Blur/contrast warnings, wrong category, prompt injection flagged, no auto-satisfaction on upload, contradiction preserved vs overridden -> PathDelta flips pathway & invalidates stale pack |
| SQL `0006` static contracts | `test_sql_migrations.py`, `test_db_preflight.py` | Verifies synthetic parity CHECK, `1536` dim check, HNSW + `simple` GIN FTS indexes, `regready_app_runtime` policies |
| Prompt Section 6 Live Demo | `tests/live/test_live_rag_and_docintel.py` | Live voice (Hindi `42L`) -> Gemini extraction -> confirm -> live `gemini-embedding-2` RAG -> live PNG `75L` Storage upload + Gemini Vision OCR -> contradiction -> PathDelta flip + Sarvam TTS |
| Desktop + Mobile UI | `frontend/tests/phase4.spec.ts` | Binary PDF upload -> discrepancy alert -> PathDelta recompute -> `/readiness` invalidated v1 -> `/sources` RAG CitationGuard |
