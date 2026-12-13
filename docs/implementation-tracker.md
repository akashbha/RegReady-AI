# RegReady AI — Development Backlog & Implementation Tracker

> **Governance Rule**: A task or phase may ONLY be marked `Verified` after its implementation exists and automated checks/tests have been run and observed passing in this workspace. Unconfigured external services must be explicitly noted.

---

## Phase Tracker Summary

| Phase | Scope | Status | Verification Summary |
|-------|-------|--------|----------------------|
| **Phase 0** | Environment inspection, architecture, RTM, DB schema, source manifest, threat model, design system, backlog | `Verified` | All 7 design/governance documents authored in `docs/` (`2026-12-13`). |
| **Phase 1** | Repo structure, FastAPI backend scaffold, React+TS+Vite+Tailwind+shadcn frontend shell, DB migrations, Docker/CI, initial automated tests | `Verified` | Ruff lint (`All checks passed!`), Pytest (`17 passed`), `tsc --noEmit` + Vite production build (`dist/`), Playwright E2E (`8 passed` across Desktop Chrome + Pixel 7 mobile against live FastAPI), `docker compose config -q` (`exit 0`). |
| **Phase 2** | Deterministic rules engine, Regulatory State Ledger, PathDelta, Business Context versions, labeled synthetic cases (LLM-free tests first) | `Pending` | Ready to begin on user approval. |
| **Phase 3** | Sarvam STT/TTS adapters, configurable LLM structured fact extraction, critical value confirmation workflow | `Pending` | Not started |
| **Phase 4** | Knowledge Engine ingestion, clause chunking, hybrid retrieval, citation validation, document intake & extraction | `Pending` | Not started |
| **Phase 5** | Full LangGraph workflow, Minimum Question Engine, EvidenceGraph, checklists, Readiness Pack & watermarked mock docs | `Pending` | Not started |
| **Phase 6** | AuthorityBridge escalation, Reviewer Workspace, full Auth/RBAC/RLS enforcement, audit logs, failure recovery | `Pending` | Not started |
| **Phase 7** | Real Evaluation Harness execution, adversarial stress tests, real baseline vs. refined metrics (no fabricated numbers) | `Pending` | Not started |
| **Phase 8** | Deployment documentation, live integration smoke checklist, end-to-end verification | `Pending` | Not started |

---

## Detailed Backlog (Phases 0–8)

### Phase 0: Foundations & Governance (Completed & Verified)
- [x] P0-01: Inspect local workspace and runtime toolchain (Python 3.12.10, Node 24.21.0, npm 11.19.0, Docker CLI 29.8.0, Git 2.56.0)
- [x] P0-02: Author system architecture ([docs/architecture.md](file:///d:/EY-Hackathon/docs/architecture.md))
- [x] P0-03: Author requirements traceability matrix ([docs/requirements-traceability.md](file:///d:/EY-Hackathon/docs/requirements-traceability.md))
- [x] P0-04: Author database schema design ([docs/database-schema.md](file:///d:/EY-Hackathon/docs/database-schema.md))
- [x] P0-05: Author synthetic-first regulatory source manifest ([docs/source-manifest.md](file:///d:/EY-Hackathon/docs/source-manifest.md))
- [x] P0-06: Author STRIDE threat model ([docs/threat-model.md](file:///d:/EY-Hackathon/docs/threat-model.md))
- [x] P0-07: Author design plan for forest-green / ivory / neutral enterprise UI ([docs/design-system.md](file:///d:/EY-Hackathon/docs/design-system.md))

### Phase 1: Repository, Scaffolding, Migrations & Baseline Tests (Completed & Verified)
- [x] P1-01: Initialize git repo (`main`), `.gitignore`, `.env.example`, `README.md`, `docker-compose.yml`, `.github/workflows/ci.yml`
- [x] P1-02: Create Supabase SQL migrations (`0001_initial_schema.sql`, `0002_rls_and_storage.sql`, `seed_synthetic_dev.sql`) covering 20 tables, `pgvector`, RLS, private storage buckets (`msme-documents`, `readiness-artifacts`), and append-only `audit_logs` trigger
- [x] P1-03: Scaffold FastAPI backend (`backend/`) with Pydantic v2 settings, `SecretStr` redaction, security headers middleware, RBAC JWT fail-closed guard, upload MIME/magic-byte/size validation, prompt-injection baseline screening, replaceable adapter contracts, and 10 core module contracts
- [x] P1-04: Scaffold React + TypeScript + Vite + Tailwind CSS + shadcn/ui frontend (`frontend/`) with all 12 accessible routes in the forest-green & ivory visual system, honest service status badge, language switching, and non-submission watermark notice
- [x] P1-05: Execute automated verification: `ruff check` (0 issues), `pytest -v` (`17 passed`), `npm run typecheck` + `npm run build` (passed), Playwright E2E (`8 passed` across Desktop Chrome + Pixel 7 mobile), and `docker compose config -q` (`exit 0`)

---

## Verified Working in Phase 0 & Phase 1

1. **Live FastAPI Endpoints**:
   - `GET /api/v1/health` returns liveness and governance flags (`synthetic_fixtures_enabled=true`, `organizer_journey_confirmed=false`).
   - `GET /api/v1/health/services` accurately checks environment configuration and reports `unconfigured` for `supabase_platform`, `supabase_auth_jwt`, `speech`, and `llm` when keys are absent.
   - `GET /api/v1/modules` lists all 10 core modules with Phase 1 `contract_ready` state.
   - `GET /api/v1/languages` serves 8 Indian languages (`en-IN`, `hi-IN`, `ta-IN`, `te-IN`, `bn-IN`, `mr-IN`, `kn-IN`, `gu-IN`).
   - `GET /api/v1/system/manifest` reports `SYNTHETIC PROTOTYPE - NOT FOR OFFICIAL SUBMISSION`, 7 bounded LangGraph node steps, and `PENDING-ORG-JOURNEY` (`awaiting_confirmation`) vs. `SYNTHETIC-MSME-REG-2026`.
   - `GET /api/v1/evaluation/runs` returns `metrics_available=false` and `runs=[]` with zero fabricated metrics.
   - `GET /api/v1/reviewer/queue` enforces fail-closed Bearer JWT auth (`401` missing header, `503` unconfigured secret, `403` `msme_applicant`, `200` `reviewer`/`admin`).
2. **Security & Validation Primitives**:
   - HTTP security headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Cache-Control: no-store`, `X-Request-ID`) verified on API responses.
   - Credential redaction masks configured `SecretStr` tokens.
   - Upload validation verifies byte cap, MIME allowlist (`application/pdf`, `image/jpeg`, `image/png`), and magic-byte signatures (rejects spoofed PDFs and SVG XSS).
   - Deterministic prompt-injection screening and anti-certification phrasing guard verified in unit tests.
3. **Frontend Shell & Live Wiring**:
   - All 12 required routes render cleanly on both Desktop Chrome and Pixel 7 mobile viewports with zero console/page errors, live backend state sync, >= 56px primary microphone button, interactive language switching, and honest unconfigured/empty-eval disclosures.

---

## Known Unresolved Issues & Pending Prerequisites

1. **Organizer-Prescribed Journey Pending**: Official Indian MSME regulatory pathway, official primary sources, and statutory eligibility criteria are not yet confirmed; synthetic fixtures only are planned for Phase 2.
2. **External Credentials Unconfigured**: `SUPABASE_URL`, `SUPABASE_ANON_KEY`, `SUPABASE_SERVICE_ROLE_KEY`, `SUPABASE_JWT_SECRET`, `SARVAM_API_KEY`, and `LLM_API_KEY` are not set; external speech, LLM, Auth, and DB calls remain inactive until configured.
3. **Live PostgreSQL Execution Not Yet Run**: `0001_initial_schema.sql` and `0002_rls_and_storage.sql` passed static structural tests (`test_sql_migrations.py`), but have not yet been executed against a live Supabase/PostgreSQL instance because no `DATABASE_URL` or Supabase CLI runtime is connected yet.
4. **Docker Container Build Not Yet Run**: `docker compose config -q` passed syntax validation, while building/running container images requires starting the local Windows Docker Desktop engine (currently stopped) or executing in GitHub Actions.
5. **Phase 2–8 Logic Pending**: Deterministic rule evaluation (`SYNTHETIC-MSME-REG-2026`), live Sarvam/LLM adapters, document ingestion/OCR, full LangGraph persistence, Reviewer escalation workflows, and Evaluation Harness execution are intentionally deferred to Phases 2–7.
