# RegReady AI — Phase 2 Verification Report

> **Date**: 2026-12-13  
> **Scope**: Phase 2 — Deterministic Regulatory Intelligence Engine (`SYNTHETIC-MSME-REG-2026` only; no Phase 3 speech/LLM work started)  
> **Disclaimer**: All regulatory rules, pathways, thresholds, and MSME profiles evaluated in Phase 2 are explicitly labeled synthetic development fixtures (`is_synthetic = true`). They do not reflect real Indian statutory rules or regulatory accuracy.

---

## 1. Features Genuinely Implemented

- **Business Context Manager** ([business_context/\_\_init\_\_.py](file:///d:/EY-Hackathon/backend/app/modules/business_context/__init__.py)): Normalized `Decimal`/paise monetary precision (rejecting floats), ISO dates, typed enums/lists/booleans, immutable `BusinessFactVersion` history with `superseded_version_id`, explicit differentiation of missing vs. explicit null vs. confirmed negative vs. conflicting facts, contradiction preservation, and strict separation of `user_confirmed` from `evidence_supported`.
- **Declarative Rules Engine** ([rules_engine/evaluator.py](file:///d:/EY-Hackathon/backend/app/modules/rules_engine/evaluator.py)): Closed Pydantic AST (`AndCondition | OrCondition | NotCondition | LeafCondition`), 14 operators (`eq`, `neq`, `gt`, `lt`, `gte`, `lte`, `in`, `not_in`, `exists`, `not_exists`, `is_true`, `is_false`, `contains`, `not_contains`), three-valued Kleene logic + `CONFLICT` propagation, Kahn topological dependency cycle rejection, draft/deprecated rule rejection, and synthetic environment isolation (`Settings.can_use_synthetic_rules`).
- **PathDelta Engine** ([path_delta/\_\_init\_\_.py](file:///d:/EY-Hackathon/backend/app/modules/path_delta/__init__.py)): Reverse dependency closure recomputation, preserved unaffected rules, full vs. incremental equivalence, before-and-after requirement diffs, and automatic invalidation of outdated readiness decision packs.
- **Minimum Question Engine** ([minimum_question/\_\_init\_\_.py](file:///d:/EY-Hackathon/backend/app/modules/minimum_question/__init__.py)): Transparent dependency/relevance prioritization, exclusion of inapplicable/confirmed facts, translation-ready templates, and ambiguity escalation detection.
- **EvidenceGraph** ([evidence_graph/\_\_init\_\_.py](file:///d:/EY-Hackathon/backend/app/modules/evidence_graph/__init__.py)): Typed provenance nodes/edges (`EvidenceNode`, `EvidenceEdge`) and `RequirementExplanation` objects enforcing `is_fully_supported = False` when evidence or source citations are incomplete.
- **Regulatory State Ledger** ([regulatory_ledger/\_\_init\_\_.py](file:///d:/EY-Hackathon/backend/app/modules/regulatory_ledger/__init__.py)): Independent `RequirementApplicability` (`applicable`, `conditional`, `inapplicable`, `unresolved`) and `RequirementFulfilment` (`satisfied`, `missing`, `unmet`, `conflicting`, `not_assessed`, `not_required`) axes with `VALID_STATE_COMBINATIONS` transition validation.
- **Readiness Decision Engine** ([readiness_pack/\_\_init\_\_.py](file:///d:/EY-Hackathon/backend/app/modules/readiness_pack/__init__.py)): Deterministic classification across all 7 outcomes, `StructuredDecisionPack` output, non-removable `SYNTHETIC PROTOTYPE - NOT FOR OFFICIAL SUBMISSION` watermark, and prohibited authority-claim guard (`assert_no_prohibited_claims`).
- **Synthetic Development Journey** ([synthetic_journey/\_\_init\_\_.py](file:///d:/EY-Hackathon/backend/app/modules/synthetic_journey/__init__.py)): `SYNTHETIC-MSME-REG-2026` (`7` reviewed rules across 3 pathways + conditional/prerequisite/ambiguous branches) and 10 reproducible scenarios (`SCN-01`..`SCN-10`).
- **Case Service, Repository & Auth Hardening**:
  - [services/\_\_init\_\_.py](file:///d:/EY-Hackathon/backend/app/services/__init__.py) and [repositories/\_\_init\_\_.py](file:///d:/EY-Hackathon/backend/app/repositories/__init__.py): Optimistic `expected_revision` concurrency (`409 Conflict`), `idempotency_key` replay, cross-user ownership (`403 Forbidden`), explicit `InMemoryDevCaseRepository` restricted to dev/test, production fail-closed guard.
  - [security.py](file:///d:/EY-Hackathon/backend/app/core/security.py) & [config.py](file:///d:/EY-Hackathon/backend/app/core/config.py): Added asymmetric JWKS (`ES256`/`RS256`/`EdDSA`) verification alongside `HS256`, modern `SUPABASE_PUBLISHABLE_KEY`/`SUPABASE_SECRET_KEY` support, and `app_metadata`-only role extraction.
  - [0003_phase2_hardening.sql](file:///d:/EY-Hackathon/supabase/migrations/0003_phase2_hardening.sql): Added `case_revision`, `idempotency_key` indexes, `chk_rulesets_synthetic_env_match`, `prevent_fact_version_mutation()` immutability trigger, `search_path` hardening, and `SECURITY DEFINER` privilege revocations.
- **API & Frontend Integration**: Full `/api/v1/cases/*` and `/api/v1/synthetic/*` routes ([cases.py](file:///d:/EY-Hackathon/backend/app/api/v1/cases.py)) connected across the React views while speech remains locked until Phase 3.

---

## 2. Files Created and Modified

- **Created**:
  - `supabase/migrations/0003_phase2_hardening.sql`
  - `backend/app/modules/rules_engine/__init__.py`, `backend/app/modules/rules_engine/evaluator.py`
  - `backend/app/modules/synthetic_journey/__init__.py`
  - `backend/app/repositories/__init__.py`
  - `backend/app/services/__init__.py`
  - `backend/app/api/v1/cases.py`
  - `backend/tests/test_business_context.py`, `backend/tests/test_rules_engine_and_properties.py`, `backend/tests/test_path_delta_ledger_evidence_readiness.py`, `backend/tests/test_phase2_api_and_scenarios.py`
  - `frontend/src/components/CaseContextBar.tsx`, `frontend/tests/phase2.spec.ts`
  - `docs/rules-engine-specification.md`, `docs/synthetic-journey-specification.md`, `docs/phase2-test-plan.md`, `docs/phase2-verification-report.md`
- **Modified**:
  - `.env.example`, `.gitignore`, `README.md`
  - `backend/requirements-dev.txt`, `backend/app/core/config.py`, `backend/app/core/exceptions.py`, `backend/app/core/security.py`, `backend/app/adapters/supabase_adapter.py`, `backend/app/api/v1/router.py`, `backend/app/modules/registry.py`, `backend/app/modules/business_context/__init__.py`, `backend/app/modules/minimum_question/__init__.py`, `backend/app/modules/path_delta/__init__.py`, `backend/app/modules/regulatory_ledger/__init__.py`, `backend/app/modules/evidence_graph/__init__.py`, `backend/app/modules/readiness_pack/__init__.py`, `backend/tests/test_sql_migrations.py`
  - `frontend/playwright.config.ts`, `frontend/tests/phase1.spec.ts`, `frontend/src/lib/api.ts`, `frontend/src/lib/navigation.ts`, `frontend/src/context/AppStateContext.tsx`, `frontend/src/components/AppShell.tsx`, `frontend/src/pages/VoiceWorkspacePage.tsx`, `frontend/src/pages/BusinessFactsPage.tsx`, `frontend/src/pages/RegulatoryPathwayPage.tsx`, `frontend/src/pages/DocumentChecklistPage.tsx`, `frontend/src/pages/DocumentIntakePage.tsx`, `frontend/src/pages/PathwayDeltaPage.tsx`, `frontend/src/pages/ReadinessReportPage.tsx`, `frontend/src/pages/EscalationPage.tsx`, `frontend/src/pages/SourceAdminPage.tsx`
  - `docs/architecture.md`, `docs/database-schema.md`, `docs/requirements-traceability.md`, `docs/source-manifest.md`, `docs/threat-model.md`, `docs/implementation-tracker.md`

---

## 3. Actual Test Commands and Observed Results

| Check | Command | Observed Result |
|-------|---------|-----------------|
| Backend Lint | `.\.venv\Scripts\ruff check app tests` (in `backend/`) | `All checks passed!` (exit `0`) |
| Backend Unit, Property & Integration Tests | `.\.venv\Scripts\pytest -v` (in `backend/`) | `36 passed in 2.37s` (0 warnings, includes Hypothesis property test) |
| Frontend Typecheck | `npm run typecheck` (in `frontend/`) | Exited `0` |
| Frontend Production Build | `npm run build` (in `frontend/`) | `✓ built in 2.42s` (`dist/` generated cleanly) |
| Playwright E2E (Desktop Chrome + Pixel 7 Mobile) | `npx playwright test` (in `frontend/`) | `14 passed (17.9s)` against live FastAPI + Vite dev server |
| Docker Compose Syntax Validation | `docker compose config -q` | Exited `0` |

---

## 4. PathDelta Algorithm and Dependency Handling

1. Validates rule manifest (`validate_rule_manifest`) and topologically sorts rules (`topological_sort_rules` via Kahn's algorithm).
2. Identifies direct rules referencing the modified `fact_key`, `changed_evidence_type`, or `changed_rule_ids`, then traverses reverse edges of `rule_dependencies` (`find_affected_rule_ids`) to compute the transitive subgraph.
3. Re-evaluates only affected rules in topological order while preserving prior `RuleEvaluationResult` entries for unaffected rules.
4. Maps rule outputs and `EvidenceSubmissionRecord` statuses into independent ledger items, computes `compute_ledger_diff()`, and invalidates any active `StructuredDecisionPack` when material changes or pathway shifts occur.
5. Hypothesis property tests (`test_property_incremental_equals_full_evaluation_and_deterministic`) verified incremental results equal full recomputation across generated fact transitions.

---

## 5. Before-and-After Evaluation Example (`SCN-02-FACT-CHANGE-DELTA`)

- **Before (`annual_turnover_inr = "4200000.00"`, `employee_count = 8`)**:
  - Pathway: `PATHWAY_MICRO_EXEMPT_FILING`
  - Pack `1a11822b-f5b7-43eb-a233-c7cd9b613d36` (`ready_for_mock_preparation`)
- **After (`annual_turnover_inr = "7500000.00"`)**:
  - Pathway changed: `PATHWAY_MICRO_EXEMPT_FILING` -> `PATHWAY_STANDARD_REGISTRATION`
  - Recomputed rules: `["RULE-SYN-PATH-MICRO", "RULE-SYN-PATH-STANDARD", "RULE-SYN-PATH-HIGH-IMPACT", "RULE-SYN-LEASED-PREMISES"]`
  - Preserved rules: `["RULE-SYN-ZONE-PREREQ", "RULE-SYN-SOLVENT-SAFETY", "RULE-SYN-HYBRID-CLAUSE"]`
  - Requirement diffs:
    - `REQ-SYN-MICRO-DECLARATION`: `applicable/satisfied` -> `inapplicable/not_required`
    - `REQ-SYN-STANDARD-FILING`: `inapplicable/not_required` -> `applicable/missing`
    - `REQ-SYN-LEASE-INSPECTION` (transitive via `RULE-SYN-PATH-STANDARD`): `inapplicable/not_required` -> `applicable/missing`
  - Invalidated pack: `1a11822b-f5b7-43eb-a233-c7cd9b613d36` marked `status="invalidated"`

---

## 6. EvidenceGraph Provenance Example (`SCN-01-NORMAL-PATHWAY`)

Observed `RequirementExplanation` for `REQ-SYN-MICRO-DECLARATION`:
```json
{
  "requirement_code": "REQ-SYN-MICRO-DECLARATION",
  "rule_id": "RULE-SYN-PATH-MICRO",
  "rule_version": "1.0.0",
  "rule_result": "applicable/satisfied",
  "supporting_facts": {
    "enterprise_sector": {"version_no": 1, "value": "manufacturing", "verification_status": "user_confirmed", "source_evidence_ref": "fixture:synthetic-intake"},
    "annual_turnover_inr": {"version_no": 1, "value": "3800000.00", "verification_status": "user_confirmed", "source_evidence_ref": "fixture:synthetic-intake"},
    "employee_count": {"version_no": 1, "value": 8, "verification_status": "user_confirmed", "source_evidence_ref": "fixture:synthetic-intake"}
  },
  "supporting_evidence_refs": ["e754cb5a-39a9-4775-be3d-6d275ad1080e"],
  "missing_inputs": [],
  "missing_evidence_types": [],
  "source_references": ["SYNTHETIC-DOC-MANIFESTO-2026 (Non-Official Fixture) (SYN-CL-02)"],
  "unresolved_issues": [],
  "is_fully_supported": true
}
```

---

## 7. Requirement Ledger Output (`SCN-01-NORMAL-PATHWAY`, rev 7)

| Requirement Code | Applicability | Fulfilment | Clause |
|------------------|---------------|------------|--------|
| `REQ-SYN-ZONE-CLEARANCE` | `applicable` | `satisfied` | `SYN-CL-01` |
| `REQ-SYN-MICRO-DECLARATION` | `applicable` | `satisfied` | `SYN-CL-02` |
| `REQ-SYN-STANDARD-FILING` | `inapplicable` | `not_required` | `SYN-CL-03` |
| `REQ-SYN-HIGH-IMPACT-FILING` | `inapplicable` | `not_required` | `SYN-CL-04` |
| `REQ-SYN-SOLVENT-HANDLING` | `inapplicable` | `not_required` | `SYN-CL-06` |
| `REQ-SYN-HYBRID-INTERPRETATION` | `inapplicable` | `not_required` | `SYN-CL-07` |
| `REQ-SYN-LEASE-INSPECTION` | `inapplicable` | `not_required` | `SYN-CL-05` |

---

## 8. Results of All Synthetic & Mandatory EY Scenarios

| Scenario | Observed Readiness Outcome | Observed Pathway | Revision |
|----------|----------------------------|------------------|----------|
| `SCN-01-NORMAL-PATHWAY` | `ready_for_mock_preparation` | `PATHWAY_MICRO_EXEMPT_FILING` | `7` |
| `SCN-02-FACT-CHANGE-DELTA` *(EY #1: changed fact)* | `missing_documents` | `PATHWAY_STANDARD_REGISTRATION` | `8` |
| `SCN-03-MISSING-INFO` *(EY #2a: missing info)* | `missing_information` | `None` | `3` |
| `SCN-04-MISSING-DOCS` *(EY #2b: missing docs)* | `missing_documents` | `PATHWAY_STANDARD_REGISTRATION` | `6` |
| `SCN-05-AMBIGUOUS-CONDITION` *(EY #3: ambiguous requirement)* | `human_clarification_required` | `PATHWAY_MICRO_EXEMPT_FILING` | `7` |
| `SCN-06-UNMET-CONDITION` *(EY #4: unmet condition)* | `prescribed_requirement_unmet` | `None` | `6` |
| `SCN-07-CONFLICTING-FACTS` | `conflicting_evidence` | `None` | `7` |
| `SCN-08-HUMAN-INTERVENTION` *(EY #5: human intervention)* | `human_clarification_required` | `PATHWAY_STANDARD_REGISTRATION` | `6` |
| `SCN-09-FACT-CORRECTION` | `ready_for_mock_preparation` | `PATHWAY_MICRO_EXEMPT_FILING` | `7` |
| `SCN-10-UNAUTHORIZED-APPROVAL` | `ready_for_mock_preparation` (watermarked; RBAC/authority claim tests reject bypass) | `PATHWAY_MICRO_EXEMPT_FILING` | `6` |

---

## 9. API and Frontend Integration Status

- All Phase 2 API endpoints (`/api/v1/cases/*`, `/api/v1/synthetic/*`) are live, authenticated, and integrated across `/workspace` (text clarification intake only; speech locked), `/facts`, `/pathway`, `/checklist`, `/documents`, `/delta`, `/readiness`, `/escalation`, and `/sources`.
- Invalid JWTs, unconfigured auth (`503`), missing tokens (`401`), cross-user access (`403`), and stale revision conflicts (`409`) surface explicit UI banners without fake data or auth bypass.

---

## 10. Actual Database and Docker Verification Status

- `docker compose config -q` passed (exit `0`).
- **Blocked runtime infrastructure checks**: Local Docker Desktop Linux engine pipe (`npipe:////./pipe/dockerDesktopLinuxEngine`) was unavailable, and neither `supabase` CLI nor `psql` was installed. Consequently, live execution of `0001_initial_schema.sql`–`0003_phase2_hardening.sql` against PostgreSQL, pgTAP authorization tests, live storage bucket policy tests, and live `InMemoryDevCaseRepository` -> PostgreSQL transaction persistence could not be executed locally and remain blocked pending Docker/Supabase runtime setup.

---

## 11. Remaining External Service Requirements

- Supabase project (`SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`/`SUPABASE_SECRET_KEY`, `SUPABASE_JWKS_URL` or `SUPABASE_JWT_SECRET`, `DATABASE_URL`) for live PostgreSQL + Auth + Storage.
- Sarvam AI (`SARVAM_API_KEY`) for Phase 3 STT/TTS.
- Configurable LLM credentials (`LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY`) for Phase 3 structured extraction and Phase 4 explanations.
- Confirmed official EY Techathon 7.0 organizer MSME journey & primary statutory sources before Phase 4 official ingestion.

---

## 12. Known Failures, Limitations, and Unresolved Risks

1. **In-Memory Dev Repository Limitation**: Until live Supabase PostgreSQL SQL persistence is wired in Phase 4/5, dev/test cases reside in `InMemoryDevCaseRepository` (`DEV_REPOSITORY_MODE=memory`); server restarts clear local in-memory cases (production mode fails closed).
2. **Mock Evidence Metadata Only in Phase 2**: `/api/v1/cases/{id}/documents` records synthetic evidence metadata for deterministic rule testing; binary document upload to private Supabase storage and OCR/field extraction arrive in Phase 4.
3. **Live PostgreSQL Trigger & RLS Runtime Execution Pending**: Static regex/content tests cover all 3 SQL migrations, while live PostgreSQL execution and pgTAP tests remain blocked until Docker Desktop or Supabase local/remote DB is available.
4. **Organizer Journey Unconfirmed**: Synthetic thresholds (`50,00,000.00 INR`, `10` workers, etc.) must not be mistaken for real regulatory criteria.

---

## 13. Phase 3 Readiness Assessment

- **Ready for Phase 3 (`VaaniEngine` Speech & Structured Extraction)**: Deterministic rules evaluation, `BusinessFactVersion` confirmation gating, PathDelta invalidation, Ledger axes, EvidenceGraph provenance, and Readiness classification are fully implemented, property-tested, and verified via API and Playwright E2E tests. Phase 3 can connect Sarvam STT/TTS and LLM candidate fact extraction strictly into `FactVerificationStatus.EXTRACTED` candidates requiring explicit user confirmation before entering the verified Phase 2 engine.
