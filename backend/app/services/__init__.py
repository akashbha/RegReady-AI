"""Deterministic workflow service coordinating context, PathDelta, ledger, and packs."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from app.core.config import Settings
from app.core.exceptions import (
    DomainValidationError,
    EnvironmentIsolationError,
    RevisionConflictError,
    UnauthorizedActionError,
)
from app.core.security import AuthPrincipal, UserRole, screen_prompt_injection
from app.modules.authority_bridge import EscalationSummary, EscalationTriggerReason
from app.modules.business_context import (
    BusinessContextManager,
    FactUpdateInput,
    FactVerificationStatus,
)
from app.modules.evidence_graph import EvidenceGraphBuilder
from app.modules.minimum_question import MinimumQuestionEngine
from app.modules.path_delta import EvidenceSubmissionRecord, PathDeltaEngine
from app.modules.readiness_pack import (
    ReadinessDecisionEngine,
    ReadinessOutcome,
    StructuredDecisionPack,
)
from app.modules.synthetic_journey import (
    SYNTHETIC_JOURNEY_ID,
    build_evidence_records,
    build_synthetic_rule_manifest,
    get_synthetic_scenario,
)
from app.repositories import (
    AuditEventRecord,
    BusinessCaseAggregate,
    CaseRepository,
)


class DeterministicCaseService:
    """Application service executing deterministic Phase 2 operations cleanly."""

    def __init__(self, repo: CaseRepository, settings: Settings):
        self._repo = repo
        self._settings = settings

    def _active_manifest(self):
        if not self._settings.can_use_synthetic_rules:
            raise EnvironmentIsolationError(
                "Synthetic rules cannot be loaded when production/official journey mode is active."
            )
        return build_synthetic_rule_manifest()

    @staticmethod
    def _enforce_case_access(
        aggregate: BusinessCaseAggregate,
        principal: AuthPrincipal,
        *,
        write: bool = False,
    ) -> None:
        if aggregate.owner_user_id == principal.user_id:
            return
        if principal.role in {UserRole.REVIEWER, UserRole.ADMIN} and not write:
            if aggregate.escalations or principal.role == UserRole.ADMIN:
                return
        raise UnauthorizedActionError(
            "Caller is not authorized to access or modify this business case."
        )

    @staticmethod
    def _invalidate_active_packs(
        aggregate: BusinessCaseAggregate,
        reason: str,
    ) -> list[str]:
        invalidated_ids: list[str] = []
        now = datetime.now(UTC)
        updated_packs: list[StructuredDecisionPack] = []
        for pack in aggregate.packs:
            if pack.status == "current":
                invalidated_ids.append(pack.pack_id)
                updated_packs.append(
                    pack.model_copy(
                        update={
                            "status": "invalidated",
                            "invalidated_reason": reason,
                            "invalidated_at": now,
                        }
                    )
                )
            else:
                updated_packs.append(pack)
        aggregate.packs = updated_packs
        return invalidated_ids

    def _run_evaluation_pass(
        self,
        aggregate: BusinessCaseAggregate,
        *,
        principal: AuthPrincipal,
        trigger_reason: str,
        trigger_fact_key: str | None = None,
        trigger_version_id: str | None = None,
        changed_evidence_type: str | None = None,
    ) -> BusinessCaseAggregate:
        manifest = self._active_manifest()
        active_pack_ids = [p.pack_id for p in aggregate.packs if p.status == "current"]

        snapshot = PathDeltaEngine.evaluate(
            case_id=aggregate.case_id,
            case_revision=aggregate.case_revision,
            manifest=manifest,
            facts=aggregate.facts,
            evidence_items=aggregate.evidence_items,
            settings=self._settings,
            previous_snapshot=aggregate.latest_evaluation,
            trigger_reason=trigger_reason,
            trigger_fact_key=trigger_fact_key,
            trigger_version_id=trigger_version_id,
            changed_evidence_type=changed_evidence_type,
            active_pack_ids_to_invalidate=active_pack_ids,
        )

        # Invalidate outdated packs when pathway or ledger changed (or evidence changed)
        if snapshot.delta and (
            snapshot.delta.changes or snapshot.delta.pathway_changed or changed_evidence_type
        ):
            invalidated_ids = self._invalidate_active_packs(
                aggregate,
                reason=f"Invalidated by {trigger_reason} at revision {aggregate.case_revision}",
            )
            snapshot.delta.invalidated_pack_ids = invalidated_ids

        question_plan = MinimumQuestionEngine.plan_questions(
            manifest=manifest,
            facts=aggregate.facts,
            rule_results=snapshot.rule_results,
            ledger_items=snapshot.ledger_items,
            language_code=aggregate.preferred_language,
        )

        evidence_titles = {f"doc:{ev.evidence_id}": ev.title for ev in aggregate.evidence_items}
        evidence_graph = EvidenceGraphBuilder.build_snapshot(
            case_id=aggregate.case_id,
            case_revision=aggregate.case_revision,
            execution_id=snapshot.execution_id,
            facts=aggregate.facts,
            rule_results=snapshot.rule_results,
            ledger_items=snapshot.ledger_items,
            evidence_titles=evidence_titles,
            delta_id=snapshot.delta.delta_id if snapshot.delta else None,
        )

        # Create escalation record cleanly if ambiguity triggered and none is open
        if question_plan.escalation_required and not any(
            esc.status in {"open", "in_review"} for esc in aggregate.escalations
        ):
            aggregate.escalations.append(
                EscalationSummary(
                    case_id=aggregate.case_id,
                    trigger_reason=EscalationTriggerReason.AMBIGUOUS_REQUIREMENT,
                    summary=question_plan.escalation_reason
                    or "Ambiguous synthetic regulatory requirement requires human clarification.",
                    unresolved_items=[
                        item.requirement_code for item in snapshot.ledger_items if item.is_ambiguous
                    ],
                )
            )

        audit_eval = AuditEventRecord(
            case_id=aggregate.case_id,
            actor_user_id=principal.user_id,
            actor_role=principal.role.value,
            event_type="rules_evaluated",
            action=trigger_reason,
            case_revision=aggregate.case_revision,
            detail={
                "execution_id": snapshot.execution_id,
                "evaluation_mode": snapshot.evaluation_mode,
                "evaluated_pathway": snapshot.evaluated_pathway,
                "delta_changes": len(snapshot.delta.changes) if snapshot.delta else 0,
            },
        )
        aggregate.audit_logs.append(audit_eval)

        pack = ReadinessDecisionEngine.build_decision_pack(
            case_id=aggregate.case_id,
            case_revision=aggregate.case_revision,
            version_no=len(aggregate.packs) + 1,
            facts=aggregate.facts,
            ledger_items=snapshot.ledger_items,
            question_plan=question_plan,
            evidence_graph=evidence_graph,
            evaluated_pathway=snapshot.evaluated_pathway,
            audit_references=[a.audit_id for a in aggregate.audit_logs[-5:]],
            is_synthetic=True,
            watermark_text=manifest.watermark_text,
        )

        if pack.readiness_outcome == ReadinessOutcome.HUMAN_CLARIFICATION_REQUIRED:
            aggregate.status = "escalated"
        elif pack.readiness_outcome == ReadinessOutcome.READY_FOR_MOCK_PREPARATION:
            aggregate.status = "ready_for_mock_pack"
        elif pack.readiness_outcome == ReadinessOutcome.MISSING_DOCUMENTS:
            aggregate.status = "awaiting_documents"
        else:
            aggregate.status = "active"

        aggregate.evaluated_pathway = snapshot.evaluated_pathway
        aggregate.latest_evaluation = snapshot
        aggregate.evaluation_history.append(snapshot)
        if snapshot.delta is not None:
            aggregate.delta_history.append(snapshot.delta)
        aggregate.latest_question_plan = question_plan
        aggregate.latest_evidence_graph = evidence_graph
        aggregate.packs.append(pack)
        return aggregate

    def create_case(
        self,
        *,
        principal: AuthPrincipal,
        business_name: str,
        preferred_language: str = "en-IN",
    ) -> BusinessCaseAggregate:
        manifest = self._active_manifest()
        case_id = str(uuid.uuid4())
        case_code = f"SYN-{case_id[:8].upper()}"

        aggregate = BusinessCaseAggregate(
            case_id=case_id,
            case_code=case_code,
            owner_user_id=principal.user_id,
            business_name=business_name.strip(),
            journey_id=SYNTHETIC_JOURNEY_ID,
            journey_version=manifest.journey_version,
            is_synthetic=True,
            preferred_language=preferred_language,
            case_revision=0,
        )
        aggregate.audit_logs.append(
            AuditEventRecord(
                case_id=case_id,
                actor_user_id=principal.user_id,
                actor_role=principal.role.value,
                event_type="case_created",
                action="create_synthetic_case",
                case_revision=0,
                detail={"journey_id": SYNTHETIC_JOURNEY_ID},
            )
        )
        self._run_evaluation_pass(
            aggregate,
            principal=principal,
            trigger_reason="initial_case_evaluation",
        )
        return self._repo.create_case(aggregate)

    def get_case(self, *, case_id: str, principal: AuthPrincipal) -> BusinessCaseAggregate:
        aggregate = self._repo.get_case(case_id)
        self._enforce_case_access(aggregate, principal, write=False)
        return aggregate

    def list_cases(self, *, principal: AuthPrincipal) -> list[BusinessCaseAggregate]:
        if principal.role == UserRole.ADMIN:
            return self._repo.list_all_cases()
        if principal.role == UserRole.REVIEWER:
            return [
                c
                for c in self._repo.list_all_cases()
                if c.owner_user_id == principal.user_id or bool(c.escalations)
            ]
        return self._repo.list_cases_for_owner(principal.user_id)

    def update_fact(
        self,
        *,
        case_id: str,
        principal: AuthPrincipal,
        expected_revision: int,
        update: FactUpdateInput,
        record_as_conflict_if_different: bool = False,
        auto_evaluate: bool = True,
    ) -> BusinessCaseAggregate:
        aggregate = self._repo.get_case(case_id)
        self._enforce_case_access(aggregate, principal, write=True)

        if update.idempotency_key and update.idempotency_key in aggregate.idempotency_keys_seen:
            return aggregate

        if aggregate.case_revision != expected_revision:
            raise RevisionConflictError(expected_revision, aggregate.case_revision)

        # Prompt-injection screening on string fact values / correction notes
        text_to_check = f"{update.value!s} {update.correction_reason or ''}"
        flagged, _ = screen_prompt_injection(text_to_check)
        if flagged:
            aggregate.audit_logs.append(
                AuditEventRecord(
                    case_id=case_id,
                    actor_user_id=principal.user_id,
                    actor_role=principal.role.value,
                    event_type="security_alert",
                    action="prompt_injection_detected",
                    case_revision=aggregate.case_revision,
                    detail={"fact_key": update.fact_key},
                )
            )
            raise DomainValidationError(
                "Input flagged by prompt-injection safety screen.",
                code="prompt_injection_flagged",
            )

        manifest = self._active_manifest()
        schema = manifest.fact_schemas.get(update.fact_key)
        if schema is None:
            raise DomainValidationError(
                f"Unknown fact_key '{update.fact_key}' for journey '{manifest.journey_id}'."
            )

        updated_record, new_ver, replayed = BusinessContextManager.apply_fact_update(
            case_id=case_id,
            existing_facts=aggregate.facts,
            schema=schema,
            update=update,
            record_as_conflict_if_different=record_as_conflict_if_different,
        )
        if replayed:
            return aggregate

        aggregate.facts[schema.fact_key] = updated_record
        aggregate.case_revision += 1
        if update.idempotency_key:
            aggregate.idempotency_keys_seen.append(update.idempotency_key)

        aggregate.audit_logs.append(
            AuditEventRecord(
                case_id=case_id,
                actor_user_id=principal.user_id,
                actor_role=principal.role.value,
                event_type="fact_updated",
                action=f"fact_{new_ver.verification_status.value}",
                case_revision=aggregate.case_revision,
                detail={
                    "fact_key": schema.fact_key,
                    "version_no": new_ver.version_no,
                    "version_id": new_ver.version_id,
                    "superseded_version_id": new_ver.superseded_version_id,
                    "is_conflict": new_ver.verification_status
                    == FactVerificationStatus.CONFLICTING,
                },
            )
        )

        if auto_evaluate:
            self._run_evaluation_pass(
                aggregate,
                principal=principal,
                trigger_reason=f"fact_changed:{schema.fact_key}",
                trigger_fact_key=schema.fact_key,
                trigger_version_id=new_ver.version_id,
            )
        else:
            self._invalidate_active_packs(
                aggregate,
                reason=f"Pending fact update on '{schema.fact_key}' prior to re-evaluation",
            )

        return self._repo.save_case_with_revision_check(
            aggregate,
            expected_revision=expected_revision,
        )

    def register_evidence(
        self,
        *,
        case_id: str,
        principal: AuthPrincipal,
        expected_revision: int,
        evidence_type: str,
        title: str,
        status: str = "verified",
        idempotency_key: str | None = None,
    ) -> BusinessCaseAggregate:
        aggregate = self._repo.get_case(case_id)
        self._enforce_case_access(aggregate, principal, write=True)

        if idempotency_key and idempotency_key in aggregate.idempotency_keys_seen:
            return aggregate
        if aggregate.case_revision != expected_revision:
            raise RevisionConflictError(expected_revision, aggregate.case_revision)

        record = EvidenceSubmissionRecord(
            case_id=case_id,
            evidence_type=evidence_type.strip(),
            title=title.strip(),
            status=status,
        )
        aggregate.evidence_items.append(record)
        aggregate.case_revision += 1
        if idempotency_key:
            aggregate.idempotency_keys_seen.append(idempotency_key)

        aggregate.audit_logs.append(
            AuditEventRecord(
                case_id=case_id,
                actor_user_id=principal.user_id,
                actor_role=principal.role.value,
                event_type="evidence_registered",
                action=f"evidence_{status}",
                case_revision=aggregate.case_revision,
                detail={
                    "evidence_id": record.evidence_id,
                    "evidence_type": record.evidence_type,
                },
            )
        )

        self._run_evaluation_pass(
            aggregate,
            principal=principal,
            trigger_reason=f"evidence_changed:{record.evidence_type}",
            changed_evidence_type=record.evidence_type,
        )
        return self._repo.save_case_with_revision_check(
            aggregate,
            expected_revision=expected_revision,
        )

    def evaluate_case(
        self,
        *,
        case_id: str,
        principal: AuthPrincipal,
        expected_revision: int,
        idempotency_key: str | None = None,
    ) -> BusinessCaseAggregate:
        aggregate = self._repo.get_case(case_id)
        self._enforce_case_access(aggregate, principal, write=True)

        if idempotency_key and idempotency_key in aggregate.idempotency_keys_seen:
            return aggregate
        if aggregate.case_revision != expected_revision:
            raise RevisionConflictError(expected_revision, aggregate.case_revision)

        aggregate.case_revision += 1
        if idempotency_key:
            aggregate.idempotency_keys_seen.append(idempotency_key)

        self._run_evaluation_pass(
            aggregate,
            principal=principal,
            trigger_reason="explicit_full_recomputation",
        )
        return self._repo.save_case_with_revision_check(
            aggregate,
            expected_revision=expected_revision,
        )

    def instantiate_synthetic_scenario(
        self,
        *,
        scenario_id: str,
        principal: AuthPrincipal,
        apply_follow_up: bool = True,
    ) -> BusinessCaseAggregate:
        if not self._settings.can_use_synthetic_rules:
            raise EnvironmentIsolationError(
                "Synthetic scenario instantiation is forbidden in production/official mode."
            )
        spec = get_synthetic_scenario(scenario_id)
        if spec is None:
            raise DomainValidationError(f"Unknown synthetic scenario '{scenario_id}'.")

        created = self.create_case(
            principal=principal,
            business_name=spec.business_name,
            preferred_language="en-IN",
        )

        current = created
        for ev_item in build_evidence_records(current.case_id, spec.initial_evidence):
            current = self.register_evidence(
                case_id=current.case_id,
                principal=principal,
                expected_revision=current.case_revision,
                evidence_type=ev_item.evidence_type,
                title=ev_item.title,
                status=ev_item.status,
            )

        for fact_input in spec.initial_facts:
            current = self.update_fact(
                case_id=current.case_id,
                principal=principal,
                expected_revision=current.case_revision,
                update=fact_input,
                record_as_conflict_if_different=False,
                auto_evaluate=True,
            )

        if apply_follow_up:
            for follow_fact, as_conflict in spec.follow_up_facts:
                current = self.update_fact(
                    case_id=current.case_id,
                    principal=principal,
                    expected_revision=current.case_revision,
                    update=follow_fact,
                    record_as_conflict_if_different=as_conflict,
                    auto_evaluate=True,
                )

        return current
