# RegReady AI — Phase 2 Test Plan

> **Scope**: Deterministic Business Context, Declarative Rules Engine, PathDelta Recomputation, Minimum Question Engine, EvidenceGraph, Regulatory State Ledger, Readiness Decision Engine, Security/RBAC, SQL Hardening, and Frontend Integration.

## 1. Backend Unit & Property-Based Suites (`backend/tests/`)

| Suite File | Coverage |
|------------|----------|
| [test_business_context.py](file:///d:/EY-Hackathon/backend/tests/test_business_context.py) | `Decimal` paise minor-unit precision, `float` rejection, negative integer rejection, missing vs. explicit null vs. confirmed negative answers, refusal of user-confirmation masquerading as `evidence_supported`, immutable version chain, idempotent replay, contradiction preservation & resolution. |
| [test_rules_engine_and_properties.py](file:///d:/EY-Hackathon/backend/tests/test_rules_engine_and_properties.py) | All 14 leaf operators + nested `AND`/`OR`/`NOT`, exact threshold boundary values (`5000000.00` vs `5000000.01`, `50000000.00` vs `50000000.01`, `10` vs `11` workers), invalid schema/operator/draft rejection, cycle detection, synthetic environment isolation in `production` and `organizer_journey_confirmed=True`, Hypothesis property-based equivalence between incremental PathDelta and full recomputation across random business transitions. |
| [test_path_delta_ledger_evidence_readiness.py](file:///d:/EY-Hackathon/backend/tests/test_path_delta_ledger_evidence_readiness.py) | Invalid applicability/fulfilment pair rejection, Minimum Question exclusion of inapplicable facts + ambiguity escalation, transitive dependency activation (`RULE-SYN-ZONE-PREREQ -> RULE-SYN-PATH-STANDARD -> RULE-SYN-LEASED-PREMISES`), missing EvidenceGraph provenance blocking `ready_for_mock_preparation`, prohibited approval wording guard, RS256 JWKS JWT verification + `user_metadata.role` escalation rejection. |
| [test_phase2_api_and_scenarios.py](file:///d:/EY-Hackathon/backend/tests/test_phase2_api_and_scenarios.py) | Full HTTP API execution of all 10 `SYNTHETIC_DEMO_SCENARIOS` (`SCN-01`..`SCN-10`), draft invalidation & delta history verification, idempotent replay via API, optimistic concurrency `409 Conflict`, cross-user `403` isolation, production fail-closed `403`, unauthenticated `401`/`503` fail-closed checks. |
| [test_sql_migrations.py](file:///d:/EY-Hackathon/backend/tests/test_sql_migrations.py) | Static validation of `0001_initial_schema.sql`, `0002_rls_and_storage.sql`, and `0003_phase2_hardening.sql` (immutability triggers, `case_revision`, `chk_rulesets_synthetic_env_match`, `SECURITY DEFINER` privilege revocations). |

## 2. Frontend Typecheck, Build & Playwright E2E (`frontend/tests/`)

| Suite File | Coverage |
|------------|----------|
| [phase1.spec.ts](file:///d:/EY-Hackathon/frontend/tests/phase1.spec.ts) | Synthetic prototype banner, speech locked until Phase 3 (`>= 56px` control), language switching, all 12 views error-free, non-fabricated Source Admin & Evaluation Dashboard across Desktop Chrome + Pixel 7 mobile. |
| [phase2.spec.ts](file:///d:/EY-Hackathon/frontend/tests/phase2.spec.ts) | Invalid JWT error feedback (`401`), authenticated loading of `SCN-02-FACT-CHANGE-DELTA`, PathDelta diff inspection (`/delta`), dual-axis ledger & EvidenceGraph snapshot (`/pathway`), live fact correction (`/facts`), watermarked Readiness Decision Pack (`/readiness`), and ambiguous clause AuthorityBridge escalation (`SCN-05`, `/escalation`). |

## 3. Infrastructure & Local DB Verification

- When Docker Desktop + local Supabase CLI / PostgreSQL are available: run migrations `0001`–`0003` against clean local DB and execute pgTAP / SQL RLS isolation checks.
- When local Docker Desktop daemon is stopped and `supabase`/`psql` are absent: run `docker compose config -q` and explicitly log blocked live SQL runtime tests in `phase2-verification-report.md`.
