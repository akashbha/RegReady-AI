# RegReady AI — Development Backlog & Implementation Tracker

> **Governance Rule**: A task or phase may ONLY be marked `Verified` after its implementation exists and automated checks/tests have been run and observed passing in this workspace. Unconfigured external services must be explicitly noted.

---

## Phase Tracker Summary

| Phase | Scope | Status | Verification Summary |
|-------|-------|--------|----------------------|
| **Phase 0** | Environment inspection, architecture, RTM, DB schema, source manifest, threat model, design system, backlog | `Verified` | All 7 design/governance documents authored in `docs/` (`2026-12-13`). |
| **Phase 1** | Repo structure, FastAPI backend scaffold, React+TS+Vite+Tailwind+shadcn frontend shell, DB migrations, Docker/CI, initial automated tests | `Verified` | Ruff lint, Pytest (`17 passed`), `tsc` + Vite build, Playwright E2E (`8 passed`), `docker compose config -q`. |
| **Phase 2** | Deterministic rules engine, Business Context versions, Regulatory State Ledger, PathDelta, Minimum Question, EvidenceGraph, Readiness Decision Engine, `SYNTHETIC-MSME-REG-2026`, API & frontend integration | `Verified` | Ruff lint (`All checks passed!`), Pytest (`36 passed in 2.37s`, incl. Hypothesis property tests & 10 scenarios), `tsc` + Vite build (`2.42s`), Playwright E2E (`14 passed` across Desktop Chrome + Pixel 7 mobile), `docker compose config -q` (`exit 0`). Report: [phase2-verification-report.md](file:///d:/EY-Hackathon/docs/phase2-verification-report.md). |
| **Phase 3** | Sarvam STT/TTS adapters, configurable LLM structured fact extraction, critical value confirmation workflow | `Pending` | Ready to begin on user review/approval. |
| **Phase 4** | Knowledge Engine ingestion, clause chunking, hybrid retrieval, citation validation, live PostgreSQL persistence, document intake & extraction | `Pending` | Not started |
| **Phase 5** | Full LangGraph workflow, PDF readiness/mock artifact rendering, EvidenceGraph UI graph | `Pending` | Not started |
| **Phase 6** | AuthorityBridge reviewer queue workflow, full Auth/RBAC/RLS enforcement, audit logs, failure recovery | `Pending` | Not started |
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

### Phase 3–8: Queued
- [ ] Phase 3: Sarvam STT/TTS + LLM candidate extraction (`extracted` -> critical value confirmation)
- [ ] Phase 4: Knowledge Engine ingestion, hybrid retrieval, live PostgreSQL repository, private document binary upload + extraction
- [ ] Phase 5: Bounded LangGraph workflow checkpoints & watermarked PDF generation
- [ ] Phase 6: Reviewer Workspace escalation resolution & failure recovery
- [ ] Phase 7: Real Evaluation Harness execution & adversarial stress suite
- [ ] Phase 8: Final deployment docs & live E2E verification

---

## Known Unresolved Issues (Phase 2 Exit)
1. **Organizer-Prescribed Journey Pending**: Exact official Indian MSME regulatory pathway and primary sources remain unconfirmed; `SYNTHETIC-MSME-REG-2026` fixtures are isolated to dev/test.
2. **External Credentials Unconfigured**: `SUPABASE_URL`, `SARVAM_API_KEY`, and `LLM_API_KEY` are unset.
3. **Live PostgreSQL / pgTAP / Storage Runtime Blocked Locally**: Docker Desktop engine pipe is inactive and `supabase` CLI / `psql` are not installed; SQL migrations `0001`–`0003` are verified statically, not yet executed against a live database.
4. **In-Memory Dev Persistence**: Active Phase 2 endpoints use `InMemoryDevCaseRepository` when `DEV_REPOSITORY_MODE=memory` in dev/test; production mode fails closed.
