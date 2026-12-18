# RegReady AI — Phase 6 AuthorityBridge & Human-in-the-Loop Specification

## 1. Boundary & Role Principles

- **Environment**: Strictly `SYNTHETIC-MSME-REG-2026` (`ORGANIZER_JOURNEY_CONFIRMED=false`).
- **Non-Authority Guarantee**: Simulated human reviewers act exclusively as clarification facilitators and evidence triage reviewers. Reviewers NEVER act as government officers, NEVER issue compliance certification or official approval, NEVER submit live government applications, and NEVER override deterministic rules (`PathDeltaEngine` + `Regulatory State Ledger`).

## 2. Deterministic Escalation State Machine

Status values in `public.escalation_cases`:

1. `open` — Escalation created automatically (e.g., `AMBIGUOUS_REQUIREMENT` from `MinimumQuestionEngine`) or via applicant `USER_REQUESTED` / unresolved trigger. Duplicate active escalations (`status IN ('open', 'in_review', 'returned_to_user')`) for the same `(case_id, trigger_reason)` are blocked both in domain logic (`duplicate_active_escalation`) and PostgreSQL (`uq_escalation_cases_active_trigger`).
2. `in_review` — Assigned by an administrator to a verified `reviewer` or `admin` profile, or actively started (`start-review`) by the assigned reviewer/admin.
3. `returned_to_user` — Reviewer/admin requests specific missing facts or supporting documents (`request-clarification`). Only when `returned_to_user` may the case owner submit a clarification response (`respond`), transitioning back to `in_review` (if assigned) or `open` and executing deterministic `PathDelta` recomputation and stale pack invalidation.
4. `resolved` — Terminal state for normal reviewers (`resolved_by` and `resolved_at` pinned to the authenticated actor). Only an `admin` may execute an audited `reopen` (`resolved -> in_review`).

## 3. Resolution Authority Controls (`AuthorityBridgeEngine`)

Permitted outcomes (`EscalationResolutionOutcome`):
- `clarification_provided_re_evaluate` — Requires active SourceVault citation matching `journey_code` & `is_synthetic`, and CANNOT override deterministically `unmet` mandatory rules.
- `evidence_accepted_continue` — Blocked if `unmet` mandatory rules, unresolved contradictions/disputed extractions, or missing mandatory evidence remain. Requires active SourceVault citation.
- `mandatory_condition_remains_unmet` — Confirms unmet rule accurately while keeping readiness incomplete (`prescribed_requirement_unmet`).
- `evidence_discrepancy_confirmed` — Records confirmed conflict without certifying eligibility.
- `manual_expert_guidance_issued` — Records source-grounded clarification notes.

Prohibited certification phrasing (`official approval`, `government approval`, `legally binding compliance`, `portal filing approved`, `override deterministic rule`, `waive mandatory requirement`, plus regex patterns) is blocked across all reviewer notes, questions, and summaries.

## 4. Sanitized Reviewer Dossier (`EscalationDossierPacket`)

Dossiers omit raw conversation transcripts, raw storage object paths, and binary file bytes. Reviewer payloads contain case identity, confirmed fact versions & provenance refs, unconfirmed fact keys, unresolved contradictions, applicable ledger requirements, active SourceVault citations, missing documents, decision history, EvidenceGraph links, requested questions, applicant response, permitted next actions, and mandatory synthetic non-certification disclaimers.

## 5. Persistence & Optimistic Concurrency (Migration `0009`)

Staged migration [0009_phase6_authority_bridge_decisions.sql](file:///d:/EY-Hackathon/supabase/migrations/0009_phase6_authority_bridge_decisions.sql) (SHA-256 `34b44d126d562e967224c53e9e73b498dc8e872a5255e3cef711c687500796c0`):
- Extends `public.escalation_cases` with revision/ruleset/dossier/question/response/resolution metadata and composite uniqueness `(id, case_id)`.
- Creates append-only `public.escalation_decisions` protected by `prevent_escalation_decision_mutation()` and composite FK `(escalation_id, case_id)`.
- Uses `public.current_auth_uid()` inside `enforce_escalation_governance()` (never raw `auth.uid()` inside `SECURITY INVOKER` triggers).
- Grants bounded `can_review_case()` re-evaluation writes on `business_cases` (guarded by `protect_business_case_reviewer_reeval()`), `rule_executions`, `regulatory_state_ledger`, `path_deltas`, `evidence_edges`, `readiness_packs`, and `readiness_pack_source_citations`, while leaving confirmed applicant facts, versions, documents, and transcripts owner-only.
