# RegReady AI — Phase 6 Reviewer Workflow & Security Test Plan

## 1. Offline Unit & API Suite ([test_phase6_authority_bridge.py](file:///d:/EY-Hackathon/backend/tests/test_phase6_authority_bridge.py))

Covers:
1. Ambiguous scenario (`SCN-08-HUMAN-INTERVENTION`) auto-escalation creation & duplicate active escalation prevention.
2. Strict RBAC isolation (`403` for applicants & unassigned reviewers; `422` for forged JSON body actor/role fields via `extra="forbid"`).
3. Admin-only assignment, reassignment, and unassignment with immediate access revocation for removed reviewers.
4. Full bounded lifecycle (`open -> in_review -> returned_to_user -> in_review -> resolved -> admin reopen`) with `escalation_decisions` and `audit_logs` provenance.
5. Scoped idempotency replay and HTTP `409` payload/revision conflict rejection.
6. Authority boundaries: rejection of prohibited certification phrasing, unmet-condition override attempts (`SCN-06`), missing/non-runtime SourceVault citations, and `POST /api/v1/cases/{id}/submit` HTTP `403`.
7. Simulated FastAPI app restart state survival.

## 2. Isolated PostgreSQL 17 Migration & RLS Suite ([test_postgres17_0009_authority_bridge.py](file:///d:/EY-Hackathon/backend/tests/db_integration/test_postgres17_0009_authority_bridge.py))

Verifies under `regready_app_runtime` (`NOBYPASSRLS`, no `auth` schema `USAGE`):
- Both Fresh (`0001`–`0009`) and Upgrade (`0001`–`0005` -> seed -> `0006`–`0009`) migration paths + exact SHA-256 verification.
- Table privilege boundary (`regready_app_runtime` has `SELECT, INSERT` only on `escalation_decisions`).
- Database trigger enforcement of valid state transitions, non-applicant assignees, owner `returned_to_user` guard, and `escalation_decisions` immutability.
- Cross-reviewer queue & case isolation after reassignment and full hydration across repository restarts.

## 3. Desktop & Mobile Playwright E2E Suite ([phase6.spec.ts](file:///d:/EY-Hackathon/frontend/tests/phase6.spec.ts))

Verifies across `Desktop Chrome` and `Pixel 7` mobile viewports:
- SourceVault synthetic citation creation & activation.
- Applicant `SCN-08` escalation visibility and `/reviewer` `403` denial.
- Admin reviewer assignment -> Reviewer clarification request -> Applicant multilingual (`/language` -> `hi-IN`) clarification response -> Reviewer citation-backed resolution -> Applicant resolution timeline & summary.
