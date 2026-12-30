"""Deterministic workflow service coordinating context, PathDelta, ledger, and packs."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime

from app.adapters.storage import (
    PrivateDocumentStorage,
    SignedDownloadUrl,
    StoredObjectData,
    build_case_document_object_path,
)
from app.core.config import Settings
from app.core.exceptions import (
    DomainValidationError,
    EnvironmentIsolationError,
    IdempotencyConflictError,
    NotFoundDomainError,
    RevisionConflictError,
    UnauthorizedActionError,
)
from app.core.security import (
    AuthPrincipal,
    UserRole,
    screen_prompt_injection,
    validate_upload_metadata_and_magic_bytes,
)
from app.modules.authority_bridge import (
    AuthorityBridgeEngine,
    EscalationActionType,
    EscalationDecisionRecord,
    EscalationDossierPacket,
    EscalationResolutionOutcome,
    EscalationSummary,
    EscalationTriggerReason,
)
from app.modules.authority_bridge.pdf import render_escalation_pdf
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
    ReadinessPdfArtifactMeta,
    StructuredDecisionPack,
    _canonical_uuid_segment,
    build_readiness_pdf_object_path,
)
from app.modules.readiness_pack.pdf_renderer import ReadinessPdfRenderer
from app.modules.regulatory_ledger import RequirementApplicability, RequirementFulfilment
from app.modules.synthetic_journey import (
    SYNTHETIC_JOURNEY_ID,
    build_evidence_records,
    build_synthetic_rule_manifest,
    get_synthetic_scenario,
)
from app.repositories import (
    AuditEventRecord,
    BusinessCaseAggregate,
    CaseDocumentRecord,
    CaseRepository,
    ReviewerQueueItem,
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
        if not write:
            if principal.role == UserRole.ADMIN:
                return
            if principal.role == UserRole.REVIEWER and any(
                esc.assigned_reviewer_id == principal.user_id for esc in aggregate.escalations
            ):
                return
        raise UnauthorizedActionError(
            "Caller is not authorized to access or modify this business case."
        )

    @staticmethod
    def _hash_payload(payload: object) -> str:
        serialized = json.dumps(payload, sort_keys=True, default=str)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    @classmethod
    def _check_idempotency(
        cls,
        aggregate: BusinessCaseAggregate,
        *,
        scope: str,
        idempotency_key: str | None,
        payload: object,
    ) -> tuple[bool, str | None, str | None]:
        """Validate scoped idempotency key and reject conflicting payload reuse."""
        if not idempotency_key:
            return False, None, None
        scoped_key = f"{scope}:{idempotency_key.strip()}"
        payload_hash = cls._hash_payload(payload)
        existing_hash = aggregate.idempotency_payloads.get(scoped_key)
        if existing_hash is not None:
            if existing_hash != payload_hash:
                raise IdempotencyConflictError(idempotency_key)
            return True, scoped_key, payload_hash
        return False, scoped_key, payload_hash

    @staticmethod
    def _validate_evidence_reference(
        aggregate: BusinessCaseAggregate,
        update: FactUpdateInput,
    ) -> str | None:
        """Validate doc:<evidence_id> contract & resolve verified storage_document_id."""
        if update.source_type == "document" or update.source_evidence_ref.startswith("doc:"):
            if not update.source_evidence_ref.startswith("doc:"):
                raise DomainValidationError(
                    "Documentary source_type requires a 'doc:<evidence_id>' reference.",
                    code="invalid_evidence_reference",
                )
            ref_id = update.source_evidence_ref.removeprefix("doc:")
            matched_ev = next(
                (ev for ev in aggregate.evidence_items if ev.evidence_id == ref_id),
                None,
            )
            if matched_ev is None:
                raise DomainValidationError(
                    f"Referenced evidence record '{update.source_evidence_ref}' does not exist.",
                    code="missing_evidence_reference",
                )
            if matched_ev.case_id != aggregate.case_id:
                raise DomainValidationError(
                    f"Evidence record '{matched_ev.evidence_id}' belongs to a different case.",
                    code="cross_case_evidence_reference",
                )
            if matched_ev.storage_document_id is not None:
                matched_doc = next(
                    (
                        d
                        for d in aggregate.documents
                        if d.document_id == matched_ev.storage_document_id
                    ),
                    None,
                )
                if matched_doc is None or matched_doc.case_id != aggregate.case_id:
                    raise DomainValidationError(
                        f"Evidence record '{matched_ev.evidence_id}' references document "
                        f"'{matched_ev.storage_document_id}' which is missing or belongs to "
                        "another case.",
                        code="cross_case_or_missing_document_reference",
                    )
                return matched_doc.document_id
        return None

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
        auto_escalate: bool = True,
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

        # Invalidate outdated packs whenever pathway, ledger, facts, or evidence change
        if snapshot.delta and (
            snapshot.delta.changes
            or snapshot.delta.pathway_changed
            or trigger_fact_key is not None
            or changed_evidence_type is not None
            or trigger_reason.startswith("document_resolution:")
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

        # Create escalation record cleanly if ambiguity triggered and none is active
        if auto_escalate and question_plan.escalation_required and not any(
            esc.status in {"open", "in_review", "returned_to_user"}
            and esc.trigger_reason == EscalationTriggerReason.AMBIGUOUS_REQUIREMENT
            for esc in aggregate.escalations
        ):
            esc_summary = (
                question_plan.escalation_reason
                or "Ambiguous synthetic regulatory requirement requires human clarification."
            )
            unresolved_codes = [
                item.requirement_code for item in snapshot.ledger_items if item.is_ambiguous
            ]
            new_esc = EscalationSummary(
                case_id=aggregate.case_id,
                trigger_reason=EscalationTriggerReason.AMBIGUOUS_REQUIREMENT,
                summary=esc_summary,
                unresolved_items=unresolved_codes,
                case_revision=aggregate.case_revision,
                ruleset_version=manifest.ruleset_version,
                last_action_by=principal.user_id,
                last_action_at=datetime.now(UTC),
            )
            new_esc.decision_history.append(
                EscalationDecisionRecord(
                    escalation_id=new_esc.escalation_id,
                    case_id=aggregate.case_id,
                    action_type=EscalationActionType.ESCALATED,
                    from_status=None,
                    to_status="open",
                    actor_user_id=principal.user_id,
                    actor_role=principal.role.value,
                    summary=esc_summary,
                    details={
                        "trigger_reason": EscalationTriggerReason.AMBIGUOUS_REQUIREMENT.value,
                        "unresolved_items": unresolved_codes,
                    },
                    case_revision=aggregate.case_revision,
                    ruleset_version=manifest.ruleset_version,
                )
            )
            aggregate.escalations.append(new_esc)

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

        doc_contradiction_summary = [
            f"{d.field_key}: speech/case={d.spoken_value} vs doc={d.document_value} "
            f"({d.description})"
            for ext in aggregate.document_extractions
            for d in ext.discrepancies
        ]
        delta_text = None
        if snapshot.delta is not None:
            delta_text = (
                f"Pathway {snapshot.delta.previous_pathway or 'NONE'} -> "
                f"{snapshot.delta.new_pathway or 'NONE'} "
                f"({len(snapshot.delta.changes)} requirement transitions; "
                f"invalidated {len(snapshot.delta.invalidated_pack_ids)} prior pack(s))"
            )
        esc_reasons = [
            f"{esc.trigger_reason.value} ({esc.status}): {esc.summary}"
            for esc in aggregate.escalations
        ]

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
            business_name=aggregate.business_name,
            journey_id=manifest.journey_id,
            journey_version=manifest.journey_version,
            ruleset_id=manifest.ruleset_id,
            ruleset_version=manifest.ruleset_version,
            document_contradiction_summary=doc_contradiction_summary,
            delta_summary=delta_text,
            escalation_reasons=esc_reasons,
            active_escalation_statuses=[
                esc.status for esc in aggregate.escalations if esc.status != "resolved"
            ],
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
        for esc in aggregate.escalations:
            if esc.status in {"open", "in_review", "returned_to_user"}:
                esc.dossier = self._build_case_dossier(
                    aggregate,
                    esc,
                    manifest=manifest,
                    ledger_items=snapshot.ledger_items,
                    evidence_edges=evidence_graph.edges,
                    missing_documents=pack.missing_evidence,
                )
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
        return self._repo.create_case(aggregate, principal=principal)

    def get_case(self, *, case_id: str, principal: AuthPrincipal) -> BusinessCaseAggregate:
        aggregate = self._repo.get_case(case_id, principal=principal)
        self._enforce_case_access(aggregate, principal, write=False)
        return aggregate

    def list_cases(self, *, principal: AuthPrincipal) -> list[BusinessCaseAggregate]:
        if principal.role == UserRole.ADMIN:
            return self._repo.list_all_cases(principal=principal)
        if principal.role == UserRole.REVIEWER:
            return [
                c
                for c in self._repo.list_all_cases(principal=principal)
                if c.owner_user_id == principal.user_id
                or any(esc.assigned_reviewer_id == principal.user_id for esc in c.escalations)
            ]
        return self._repo.list_cases_for_owner(principal.user_id, principal=principal)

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
        aggregate = self._repo.get_case(case_id, principal=principal)
        self._enforce_case_access(aggregate, principal, write=True)

        replayed_req, scoped_key, payload_hash = self._check_idempotency(
            aggregate,
            scope="update_fact",
            idempotency_key=update.idempotency_key,
            payload={
                "fact_key": update.fact_key,
                "value": update.value,
                "is_explicit_null": update.is_explicit_null,
                "source_evidence_ref": update.source_evidence_ref,
                "source_type": update.source_type,
                "confirmation_status": update.confirmation_status.value,
                "verification_status": update.verification_status.value,
                "correction_reason": update.correction_reason,
                "record_as_conflict_if_different": record_as_conflict_if_different,
            },
        )
        if replayed_req:
            return aggregate

        if aggregate.case_revision != expected_revision:
            raise RevisionConflictError(expected_revision, aggregate.case_revision)

        resolved_doc_id = self._validate_evidence_reference(aggregate, update)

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
            resolved_source_document_id=resolved_doc_id,
        )
        if replayed:
            return aggregate

        aggregate.facts[schema.fact_key] = updated_record
        aggregate.case_revision += 1
        if update.idempotency_key and scoped_key and payload_hash:
            aggregate.idempotency_keys_seen.append(update.idempotency_key)
            aggregate.idempotency_payloads[scoped_key] = payload_hash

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
            principal=principal,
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
        evidence_id: str | None = None,
        storage_document_id: str | None = None,
    ) -> BusinessCaseAggregate:
        aggregate = self._repo.get_case(case_id, principal=principal)
        self._enforce_case_access(aggregate, principal, write=True)

        replayed, scoped_key, payload_hash = self._check_idempotency(
            aggregate,
            scope="register_evidence",
            idempotency_key=idempotency_key,
            payload={
                "evidence_type": evidence_type.strip(),
                "title": title.strip(),
                "status": status,
                "storage_document_id": storage_document_id,
            },
        )
        if replayed:
            return aggregate
        if aggregate.case_revision != expected_revision:
            raise RevisionConflictError(expected_revision, aggregate.case_revision)

        validated_doc_id: str | None = None
        if storage_document_id is not None:
            matched_doc = next(
                (d for d in aggregate.documents if d.document_id == storage_document_id),
                None,
            )
            if matched_doc is None or matched_doc.case_id != case_id:
                raise DomainValidationError(
                    f"Referenced document '{storage_document_id}' does not belong to "
                    f"case '{case_id}'.",
                    code="cross_case_or_missing_document_reference",
                )
            validated_doc_id = matched_doc.document_id

        record = EvidenceSubmissionRecord(
            case_id=case_id,
            evidence_type=evidence_type.strip(),
            title=title.strip(),
            status=status,
            storage_document_id=validated_doc_id,
            **({"evidence_id": evidence_id} if evidence_id else {}),
        )
        aggregate.evidence_items.append(record)
        aggregate.case_revision += 1
        if idempotency_key and scoped_key and payload_hash:
            aggregate.idempotency_keys_seen.append(idempotency_key)
            aggregate.idempotency_payloads[scoped_key] = payload_hash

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
            principal=principal,
        )

    def evaluate_case(
        self,
        *,
        case_id: str,
        principal: AuthPrincipal,
        expected_revision: int,
        idempotency_key: str | None = None,
    ) -> BusinessCaseAggregate:
        aggregate = self._repo.get_case(case_id, principal=principal)
        self._enforce_case_access(aggregate, principal, write=True)

        replayed, scoped_key, payload_hash = self._check_idempotency(
            aggregate,
            scope="evaluate_case",
            idempotency_key=idempotency_key,
            payload={"case_id": case_id, "action": "evaluate"},
        )
        if replayed:
            return aggregate
        if aggregate.case_revision != expected_revision:
            raise RevisionConflictError(expected_revision, aggregate.case_revision)

        aggregate.case_revision += 1
        if idempotency_key and scoped_key and payload_hash:
            aggregate.idempotency_keys_seen.append(idempotency_key)
            aggregate.idempotency_payloads[scoped_key] = payload_hash

        self._run_evaluation_pass(
            aggregate,
            principal=principal,
            trigger_reason="explicit_full_recomputation",
        )
        return self._repo.save_case_with_revision_check(
            aggregate,
            expected_revision=expected_revision,
            principal=principal,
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
                evidence_id=ev_item.evidence_id,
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

    def _build_case_dossier(
        self,
        aggregate: BusinessCaseAggregate,
        escalation: EscalationSummary,
        *,
        manifest=None,
        ledger_items=None,
        evidence_edges=None,
        missing_documents: list[str] | None = None,
    ) -> EscalationDossierPacket:
        active_manifest = manifest or self._active_manifest()
        contradictions = [
            c for fv in aggregate.facts.values() for c in fv.open_contradictions
        ]
        resolved_ledger = (
            ledger_items
            if ledger_items is not None
            else (
                aggregate.latest_evaluation.ledger_items
                if aggregate.latest_evaluation
                else []
            )
        )
        resolved_edges = (
            evidence_edges
            if evidence_edges is not None
            else (
                aggregate.latest_evidence_graph.edges
                if aggregate.latest_evidence_graph
                else []
            )
        )
        if missing_documents is not None:
            resolved_missing_docs = list(missing_documents)
        elif aggregate.packs:
            resolved_missing_docs = list(aggregate.packs[-1].missing_evidence)
        else:
            resolved_missing_docs = []
        return AuthorityBridgeEngine.build_dossier(
            escalation=escalation,
            case_code=aggregate.case_code,
            business_name=aggregate.business_name,
            journey_id=aggregate.journey_id,
            ruleset_version=active_manifest.ruleset_version,
            case_revision=aggregate.case_revision,
            facts=aggregate.facts,
            fact_schemas=active_manifest.fact_schemas,
            contradictions=contradictions,
            document_extractions=aggregate.document_extractions,
            ledger_items=resolved_ledger,
            packs=aggregate.packs,
            evidence_edges=resolved_edges,
            missing_documents=resolved_missing_docs,
            requested_questions=escalation.requested_questions,
        )

    @staticmethod
    def _select_escalation(
        aggregate: BusinessCaseAggregate,
        escalation_id: str | None = None,
    ) -> EscalationSummary:
        if escalation_id:
            found = next(
                (e for e in aggregate.escalations if e.escalation_id == escalation_id),
                None,
            )
            if found is None:
                raise NotFoundDomainError(
                    f"Escalation '{escalation_id}' was not found on case '{aggregate.case_id}'."
                )
            return found
        active = [
            e
            for e in reversed(aggregate.escalations)
            if e.status in {"open", "in_review", "returned_to_user"}
        ]
        if active:
            return active[0]
        if aggregate.escalations:
            return aggregate.escalations[-1]
        raise DomainValidationError(
            "Case has no escalation items.",
            code="no_escalations_to_assign",
        )

    def _require_escalation_reviewer_or_admin(
        self,
        aggregate: BusinessCaseAggregate,
        esc: EscalationSummary,
        principal: AuthPrincipal,
    ) -> None:
        if principal.role == UserRole.ADMIN:
            return
        if principal.role == UserRole.REVIEWER and esc.assigned_reviewer_id == principal.user_id:
            return
        raise UnauthorizedActionError(
            "Only an assigned reviewer or administrator may perform this escalation action."
        )

    def escalation_pdf(
        self, case_id: str, escalation_id: str, expected_revision: int, principal: AuthPrincipal
    ) -> bytes:
        aggregate = self.get_case(case_id=case_id, principal=principal)
        esc = self._select_escalation(aggregate, escalation_id)
        if not aggregate.is_synthetic or esc.case_id != aggregate.case_id:
            raise NotFoundDomainError("Synthetic review request unavailable.")
        if principal.user_id != aggregate.owner_user_id or principal.role == UserRole.REVIEWER:
            self._require_escalation_reviewer_or_admin(aggregate, esc, principal)
        if aggregate.case_revision != expected_revision:
            raise RevisionConflictError(expected_revision, aggregate.case_revision)
        dossier = self._build_case_dossier(aggregate, esc)
        accepted = sorted({
            doc.document_type for doc in aggregate.documents
            if doc.case_id == aggregate.case_id and doc.intake_status == "accepted"
        })
        return render_escalation_pdf(dossier, esc, accepted)

    def request_escalation(
        self,
        *,
        case_id: str,
        principal: AuthPrincipal,
        expected_revision: int,
        trigger_reason: EscalationTriggerReason = EscalationTriggerReason.USER_REQUESTED,
        summary: str,
        unresolved_items: list[str] | None = None,
        idempotency_key: str | None = None,
    ) -> tuple[BusinessCaseAggregate, EscalationSummary]:
        """Allow an applicant or admin to escalate an unresolved case issue cleanly."""
        aggregate = self._repo.get_case(case_id, principal=principal)
        if aggregate.owner_user_id != principal.user_id and principal.role != UserRole.ADMIN:
            raise UnauthorizedActionError(
                "Only the case owner or administrator may request escalation."
            )

        clean_summary = summary.strip()
        if not clean_summary:
            raise DomainValidationError(
                "Escalation summary cannot be empty.",
                code="empty_escalation_summary",
            )
        AuthorityBridgeEngine.assert_safe_reviewer_text(clean_summary)
        inj_flagged, matched_patterns = screen_prompt_injection(clean_summary)
        if inj_flagged:
            pats = ", ".join(matched_patterns)
            raise DomainValidationError(
                f"Escalation request rejected due to unsafe instructions ({pats}).",
                code="prompt_injection_rejected",
            )

        clean_unresolved = list(unresolved_items or [])
        is_replay, scoped_key, payload_hash = self._check_idempotency(
            aggregate,
            scope="escalation_request",
            idempotency_key=idempotency_key,
            payload={
                "expected_revision": expected_revision,
                "trigger_reason": trigger_reason.value,
                "summary": clean_summary,
                "unresolved_items": clean_unresolved,
            },
        )
        if is_replay:
            existing = next(
                (e for e in reversed(aggregate.escalations) if e.trigger_reason == trigger_reason),
                self._select_escalation(aggregate),
            )
            return aggregate, existing

        if aggregate.case_revision != expected_revision:
            raise RevisionConflictError(expected_revision, aggregate.case_revision)

        if any(
            e.trigger_reason == trigger_reason
            and e.status in {"open", "in_review", "returned_to_user"}
            for e in aggregate.escalations
        ):
            raise DomainValidationError(
                f"An active escalation for '{trigger_reason.value}' already exists on this case.",
                code="duplicate_active_escalation",
            )

        manifest = self._active_manifest()
        now_utc = datetime.now(UTC)
        aggregate.case_revision += 1
        aggregate.status = "escalated"
        if scoped_key and payload_hash:
            aggregate.idempotency_keys_seen.append(scoped_key)
            aggregate.idempotency_payloads[scoped_key] = payload_hash

        derived_unresolved = list(unresolved_items or [])
        if not derived_unresolved and aggregate.latest_evaluation:
            derived_unresolved = [
                item.requirement_code
                for item in aggregate.latest_evaluation.ledger_items
                if item.applicability == RequirementApplicability.UNRESOLVED
                or item.fulfilment_status
                in {
                    RequirementFulfilment.NOT_ASSESSED,
                    RequirementFulfilment.UNMET,
                    RequirementFulfilment.MISSING,
                    RequirementFulfilment.CONFLICTING,
                }
            ]

        new_esc = EscalationSummary(
            case_id=aggregate.case_id,
            trigger_reason=trigger_reason,
            summary=clean_summary,
            unresolved_items=derived_unresolved,
            status="open",
            case_revision=aggregate.case_revision,
            ruleset_version=manifest.ruleset_version,
            last_action_by=principal.user_id,
            last_action_at=now_utc,
            created_at=now_utc,
            updated_at=now_utc,
        )
        new_esc.dossier = self._build_case_dossier(aggregate, new_esc, manifest=manifest)
        new_esc.decision_history.append(
            EscalationDecisionRecord(
                escalation_id=new_esc.escalation_id,
                case_id=aggregate.case_id,
                action_type=EscalationActionType.ESCALATED,
                from_status=None,
                to_status="open",
                actor_user_id=principal.user_id,
                actor_role=principal.role.value,
                summary=clean_summary,
                details={
                    "trigger_reason": trigger_reason.value,
                    "unresolved_items": derived_unresolved,
                },
                case_revision=aggregate.case_revision,
                ruleset_version=manifest.ruleset_version,
                created_at=now_utc,
            )
        )
        aggregate.escalations.append(new_esc)
        aggregate.audit_logs.append(
            AuditEventRecord(
                case_id=case_id,
                actor_user_id=principal.user_id,
                actor_role=principal.role.value,
                event_type="escalation_created",
                action="request_escalation",
                case_revision=aggregate.case_revision,
                detail={
                    "escalation_id": new_esc.escalation_id,
                    "trigger_reason": trigger_reason.value,
                },
            )
        )
        saved = self._repo.save_case_with_revision_check(
            aggregate,
            expected_revision=expected_revision,
            principal=principal,
        )
        saved_esc = next(
            (e for e in saved.escalations if e.escalation_id == new_esc.escalation_id),
            new_esc,
        )
        return saved, saved_esc

    def assign_escalation_reviewer(
        self,
        *,
        case_id: str,
        principal: AuthPrincipal,
        assigned_reviewer_id: str | None,
        escalation_id: str | None = None,
        expected_revision: int | None = None,
        idempotency_key: str | None = None,
        assignment_note: str | None = None,
    ) -> BusinessCaseAggregate:
        """Admin-only assignment, reassignment, or revocation of a case escalation reviewer."""
        if principal.role != UserRole.ADMIN:
            raise UnauthorizedActionError("Only administrators can assign escalation reviewers.")
        aggregate = self._repo.get_case(case_id, principal=principal)
        is_replay, scoped_key, payload_hash = self._check_idempotency(
            aggregate,
            scope="escalation_assign",
            idempotency_key=idempotency_key,
            payload={
                "expected_revision": expected_revision,
                "escalation_id": escalation_id,
                "assigned_reviewer_id": assigned_reviewer_id,
                "assignment_note": assignment_note,
            },
        )
        if is_replay:
            return aggregate

        prev_rev = aggregate.case_revision
        if expected_revision is not None and prev_rev != expected_revision:
            raise RevisionConflictError(expected_revision, prev_rev)

        AuthorityBridgeEngine.assert_safe_reviewer_text(assignment_note)
        if assigned_reviewer_id and hasattr(self._repo, "verify_assignee_role"):
            target_role = self._repo.verify_assignee_role(assigned_reviewer_id, principal=principal)  # type: ignore[attr-defined]
            if target_role is None or target_role not in {UserRole.REVIEWER, UserRole.ADMIN}:
                raise DomainValidationError(
                    "Assigned reviewer must hold reviewer or admin role.",
                    code="invalid_reviewer_assignee",
                )

        if not aggregate.escalations:
            raise DomainValidationError(
                "Case has no active escalation items to assign.",
                code="no_escalations_to_assign",
            )

        targets = (
            [self._select_escalation(aggregate, escalation_id)]
            if escalation_id
            else (
                [e for e in aggregate.escalations if e.status != "resolved"]
                or aggregate.escalations
            )
        )
        if all(t.status == "resolved" for t in targets):
            raise DomainValidationError(
                "Resolved escalations cannot be reassigned without first reopening.",
                code="cannot_reassign_resolved_escalation",
            )

        manifest = self._active_manifest()
        now_utc = datetime.now(UTC)
        if expected_revision is not None:
            aggregate.case_revision += 1
        if scoped_key and payload_hash:
            aggregate.idempotency_keys_seen.append(scoped_key)
            aggregate.idempotency_payloads[scoped_key] = payload_hash

        for esc in targets:
            if esc.status == "resolved":
                continue
            prev_reviewer = esc.assigned_reviewer_id
            prev_status = esc.status
            esc.assigned_reviewer_id = assigned_reviewer_id
            if esc.status != "returned_to_user":
                esc.status = "in_review" if assigned_reviewer_id else "open"
            esc.case_revision = aggregate.case_revision
            esc.ruleset_version = manifest.ruleset_version
            esc.last_action_by = principal.user_id
            esc.last_action_at = now_utc
            esc.updated_at = now_utc
            esc.dossier = self._build_case_dossier(aggregate, esc, manifest=manifest)
            if assigned_reviewer_id is None:
                action_type = EscalationActionType.UNASSIGNED
                dec_summary = assignment_note or "Administrator removed reviewer assignment."
            elif prev_reviewer and prev_reviewer != assigned_reviewer_id:
                action_type = EscalationActionType.REASSIGNED
                dec_summary = assignment_note or f"Reassigned reviewer to {assigned_reviewer_id}."
            else:
                action_type = EscalationActionType.ASSIGNED
                dec_summary = assignment_note or f"Assigned reviewer {assigned_reviewer_id}."
            esc.decision_history.append(
                EscalationDecisionRecord(
                    escalation_id=esc.escalation_id,
                    case_id=aggregate.case_id,
                    action_type=action_type,
                    from_status=prev_status,
                    to_status=esc.status,
                    actor_user_id=principal.user_id,
                    actor_role=principal.role.value,
                    assigned_reviewer_id=assigned_reviewer_id,
                    summary=dec_summary,
                    details={"previous_reviewer_id": prev_reviewer},
                    case_revision=aggregate.case_revision,
                    ruleset_version=manifest.ruleset_version,
                    created_at=now_utc,
                )
            )

        aggregate.audit_logs.append(
            AuditEventRecord(
                case_id=case_id,
                actor_user_id=principal.user_id,
                actor_role=principal.role.value,
                event_type="escalation_assigned",
                action="assign_reviewer" if assigned_reviewer_id else "unassign_reviewer",
                case_revision=aggregate.case_revision,
                detail={
                    "assigned_reviewer_id": assigned_reviewer_id,
                    "escalation_ids": [t.escalation_id for t in targets],
                },
            )
        )
        return self._repo.save_case_with_revision_check(
            aggregate,
            expected_revision=prev_rev,
            principal=principal,
        )

    def upload_case_document(
        self,
        *,
        case_id: str,
        principal: AuthPrincipal,
        expected_revision: int,
        document_type: str,
        filename: str,
        mime_type: str,
        content: bytes,
        storage: PrivateDocumentStorage,
        idempotency_key: str | None = None,
    ) -> tuple[BusinessCaseAggregate, CaseDocumentRecord]:
        """Validate, store in private bucket via backend secret, and persist doc metadata."""
        aggregate = self._repo.get_case(case_id, principal=principal)
        self._enforce_case_access(aggregate, principal, write=True)

        if aggregate.case_revision != expected_revision:
            raise RevisionConflictError(expected_revision, aggregate.case_revision)

        clean_name, sha256_hex = validate_upload_metadata_and_magic_bytes(
            filename=filename,
            mime_type=mime_type,
            content=content,
            max_bytes=self._settings.max_document_bytes,
        )
        normalized_mime = mime_type.strip().lower()

        is_replay, scoped_key, payload_hash = self._check_idempotency(
            aggregate,
            scope="document_upload",
            idempotency_key=idempotency_key,
            payload={
                "document_type": document_type,
                "sha256": sha256_hex,
                "mime_type": normalized_mime,
            },
        )
        if is_replay:
            existing_match = next(
                (d for d in reversed(aggregate.documents) if d.sha256_hash == sha256_hex),
                aggregate.documents[-1] if aggregate.documents else None,
            )
            if existing_match is not None:
                return aggregate, existing_match

        document_id = str(uuid.uuid4())
        bucket = self._settings.supabase_storage_docs_bucket
        object_path = build_case_document_object_path(
            owner_user_id=aggregate.owner_user_id,
            case_id=aggregate.case_id,
            document_id=document_id,
            safe_filename=clean_name,
        )

        # Upload blob to private bucket strictly via server-side storage adapter
        storage.upload_object(
            bucket=bucket,
            object_path=object_path,
            content=content,
            content_type=normalized_mime,
        )

        new_doc = CaseDocumentRecord(
            document_id=document_id,
            case_id=aggregate.case_id,
            uploaded_by=principal.user_id,
            document_type=document_type.strip(),
            original_filename=clean_name,
            mime_type=normalized_mime,
            file_size_bytes=len(content),
            storage_bucket=bucket,
            storage_object_path=object_path,
            sha256_hash=sha256_hex,
            intake_status="uploaded",
        )
        aggregate.documents.append(new_doc)
        aggregate.case_revision += 1
        if scoped_key and payload_hash:
            aggregate.idempotency_keys_seen.append(scoped_key)
            aggregate.idempotency_payloads[scoped_key] = payload_hash

        aggregate.audit_logs.append(
            AuditEventRecord(
                case_id=aggregate.case_id,
                actor_user_id=principal.user_id,
                actor_role=principal.role.value,
                event_type="document_storage",
                action="document_uploaded",
                case_revision=aggregate.case_revision,
                detail={
                    "document_id": document_id,
                    "document_type": document_type,
                    "mime_type": normalized_mime,
                    "file_size_bytes": len(content),
                    "sha256_hash": sha256_hex,
                },
            )
        )

        try:
            saved = self._repo.save_case_with_revision_check(
                aggregate,
                expected_revision=expected_revision,
                principal=principal,
            )
        except Exception:
            # Compensating recovery: never leave orphaned private storage blobs on DB failure
            storage.delete_object(bucket=bucket, object_path=object_path)
            raise

        saved_doc = next(
            (d for d in saved.documents if d.document_id == document_id),
            new_doc,
        )
        return saved, saved_doc

    def list_case_documents(
        self,
        *,
        case_id: str,
        principal: AuthPrincipal,
    ) -> list[CaseDocumentRecord]:
        """Return metadata for private documents strictly within authorized case scope."""
        aggregate = self._repo.get_case(case_id, principal=principal)
        self._enforce_case_access(aggregate, principal, write=False)
        return list(aggregate.documents)

    def _require_authorized_document(
        self,
        *,
        case_id: str,
        document_id: str,
        principal: AuthPrincipal,
    ) -> tuple[BusinessCaseAggregate, CaseDocumentRecord]:
        aggregate = self._repo.get_case(case_id, principal=principal)
        self._enforce_case_access(aggregate, principal, write=False)
        doc = next(
            (
                d
                for d in aggregate.documents
                if d.document_id == document_id and d.case_id == case_id
            ),
            None,
        )
        if doc is None:
            raise NotFoundDomainError(
                f"Document '{document_id}' does not belong to case '{case_id}' or is restricted."
            )
        return aggregate, doc

    def get_case_document(
        self,
        *,
        case_id: str,
        document_id: str,
        principal: AuthPrincipal,
    ) -> CaseDocumentRecord:
        """Fetch one case document ensuring document_id belongs strictly to case_id."""
        _, doc = self._require_authorized_document(
            case_id=case_id,
            document_id=document_id,
            principal=principal,
        )
        return doc

    def issue_document_signed_download_url(
        self,
        *,
        case_id: str,
        document_id: str,
        principal: AuthPrincipal,
        storage: PrivateDocumentStorage,
        expires_in_seconds: int = 30,
    ) -> SignedDownloadUrl:
        """Issue short-lived signed URL after live authz checks; never logs URL/token."""
        aggregate, doc = self._require_authorized_document(
            case_id=case_id,
            document_id=document_id,
            principal=principal,
        )
        signed = storage.create_signed_download_url(
            bucket=doc.storage_bucket,
            object_path=doc.storage_object_path,
            expires_in_seconds=expires_in_seconds,
        )
        aggregate.audit_logs.append(
            AuditEventRecord(
                case_id=aggregate.case_id,
                actor_user_id=principal.user_id,
                actor_role=principal.role.value,
                event_type="document_storage",
                action="document_signed_url_issued",
                case_revision=aggregate.case_revision,
                detail={
                    "document_id": document_id,
                    "expires_in_seconds": signed.expires_in_seconds,
                },
            )
        )
        self._repo.save_case_with_revision_check(
            aggregate,
            expected_revision=aggregate.case_revision,
            principal=principal,
        )
        return signed

    def download_case_document_bytes(
        self,
        *,
        case_id: str,
        document_id: str,
        principal: AuthPrincipal,
        storage: PrivateDocumentStorage,
    ) -> tuple[CaseDocumentRecord, StoredObjectData]:
        """Verify authz at download time, log audit access, and return private bytes."""
        aggregate, doc = self._require_authorized_document(
            case_id=case_id,
            document_id=document_id,
            principal=principal,
        )
        data = storage.download_object(
            bucket=doc.storage_bucket,
            object_path=doc.storage_object_path,
        )
        aggregate.audit_logs.append(
            AuditEventRecord(
                case_id=aggregate.case_id,
                actor_user_id=principal.user_id,
                actor_role=principal.role.value,
                event_type="document_storage",
                action="document_downloaded_proxy",
                case_revision=aggregate.case_revision,
                detail={"document_id": document_id},
            )
        )
        self._repo.save_case_with_revision_check(
            aggregate,
            expected_revision=aggregate.case_revision,
            principal=principal,
        )
        return doc, data

    def _require_authorized_pack(
        self,
        *,
        case_id: str,
        pack_id: str,
        principal: AuthPrincipal,
        write: bool = False,
    ) -> tuple[BusinessCaseAggregate, StructuredDecisionPack]:
        aggregate = self._repo.get_case(case_id, principal=principal)
        self._enforce_case_access(aggregate, principal, write=write)
        pack = next((p for p in aggregate.packs if p.pack_id == pack_id), None)
        if pack is None or pack.case_id != aggregate.case_id:
            raise NotFoundDomainError(
                f"Readiness pack '{pack_id}' was not found on case '{case_id}'."
            )
        return aggregate, pack

    def _validate_readiness_artifact_location(
        self,
        aggregate: BusinessCaseAggregate,
        pack: StructuredDecisionPack,
    ) -> ReadinessPdfArtifactMeta:
        if pack.artifact is None:
            raise NotFoundDomainError(
                f"No PDF artifact has been generated yet for readiness pack '{pack.pack_id}'."
            )
        if pack.artifact.storage_bucket != self._settings.supabase_storage_packs_bucket:
            raise UnauthorizedActionError("Readiness artifact bucket violates storage isolation.")
        expected_prefix = (
            f"{_canonical_uuid_segment(aggregate.owner_user_id)}/"
            f"{_canonical_uuid_segment(aggregate.case_id)}/"
            f"{_canonical_uuid_segment(pack.pack_id)}/"
        )
        raw_path = pack.artifact.storage_object_path
        if ".." in raw_path or not raw_path.startswith(expected_prefix):
            raise UnauthorizedActionError("Readiness artifact path violates case isolation.")
        return pack.artifact

    def generate_readiness_pdf(
        self,
        *,
        case_id: str,
        pack_id: str,
        principal: AuthPrincipal,
        storage: PrivateDocumentStorage,
        language_code: str | None = None,
    ) -> tuple[BusinessCaseAggregate, StructuredDecisionPack, ReadinessPdfArtifactMeta]:
        """Render, store in private readiness-artifacts, & bind SHA-256 to pack revision."""
        aggregate, pack = self._require_authorized_pack(
            case_id=case_id,
            pack_id=pack_id,
            principal=principal,
            write=True,
        )
        if pack.status == "invalidated":
            raise DomainValidationError(
                "Cannot generate a current readiness PDF for an invalidated decision pack.",
                code="invalidated_pack_pdf_forbidden",
            )
        # Keep existing immutable artifact idempotently if already generated
        if pack.artifact is not None:
            art = self._validate_readiness_artifact_location(aggregate, pack)
            stored = storage.download_object(
                bucket=art.storage_bucket,
                object_path=art.storage_object_path,
            )
            if hashlib.sha256(stored.content).hexdigest() != art.sha256_hash:
                raise DomainValidationError(
                    "Stored PDF artifact checksum failed integrity verification.",
                    code="artifact_checksum_mismatch",
                )
            return aggregate, pack, art

        if pack.case_revision != aggregate.case_revision:
            raise RevisionConflictError(pack.case_revision, aggregate.case_revision)

        target_lang = language_code or aggregate.preferred_language
        rendered = ReadinessPdfRenderer.render(
            pack=pack,
            case_code=aggregate.case_code,
            business_name=aggregate.business_name,
            language_code=target_lang,
        )
        object_path = build_readiness_pdf_object_path(
            owner_user_id=aggregate.owner_user_id,
            case_id=aggregate.case_id,
            pack_id=pack.pack_id,
            filename=rendered.filename,
        )
        bucket = self._settings.supabase_storage_packs_bucket
        storage.upload_object(
            bucket=bucket,
            object_path=object_path,
            content=rendered.pdf_bytes,
            content_type="application/pdf",
        )
        now_utc = datetime.now(UTC)
        pack.artifact = ReadinessPdfArtifactMeta(
            storage_bucket=bucket,
            storage_object_path=object_path,
            filename=rendered.filename,
            mime_type="application/pdf",
            sha256_hash=rendered.sha256_hash,
            size_bytes=rendered.size_bytes,
            generated_at=now_utc,
            case_revision=pack.case_revision,
            language_code=target_lang,
        )
        prev_rev = aggregate.case_revision
        aggregate.case_revision += 1
        aggregate.audit_logs.append(
            AuditEventRecord(
                case_id=aggregate.case_id,
                actor_user_id=principal.user_id,
                actor_role=principal.role.value,
                event_type="artifact_generated",
                action=f"pdf_{pack.pack_type.value}",
                case_revision=aggregate.case_revision,
                detail={
                    "pack_id": pack.pack_id,
                    "pack_status": pack.status,
                    "pack_case_revision": pack.case_revision,
                    "artifact_sha256": rendered.sha256_hash,
                },
            )
        )
        try:
            saved = self._repo.save_case_with_revision_check(
                aggregate,
                expected_revision=prev_rev,
                principal=principal,
            )
        except Exception:
            try:
                storage.delete_object(bucket=bucket, object_path=object_path)
            except Exception as cleanup_exc:
                import logging

                logging.getLogger(__name__).warning(
                    "Compensating storage cleanup failed for %s: %s",
                    object_path,
                    cleanup_exc,
                )
            raise
        saved_pack = next(p for p in saved.packs if p.pack_id == pack.pack_id)
        assert saved_pack.artifact is not None
        return saved, saved_pack, saved_pack.artifact

    def download_readiness_pdf(
        self,
        *,
        case_id: str,
        pack_id: str,
        principal: AuthPrincipal,
        storage: PrivateDocumentStorage,
        allow_historical: bool = False,
    ) -> tuple[StructuredDecisionPack, StoredObjectData, str]:
        """Authorized download verifying integrity; blocks stale packs unless historical."""
        aggregate, pack = self._require_authorized_pack(
            case_id=case_id,
            pack_id=pack_id,
            principal=principal,
            write=False,
        )
        art = self._validate_readiness_artifact_location(aggregate, pack)
        data = storage.download_object(
            bucket=art.storage_bucket,
            object_path=art.storage_object_path,
        )
        if hashlib.sha256(data.content).hexdigest() != art.sha256_hash:
            raise DomainValidationError(
                "Stored PDF artifact checksum failed integrity verification.",
                code="artifact_checksum_mismatch",
            )
        if pack.status == "invalidated":
            if not allow_historical:
                raise DomainValidationError(
                    "Stored readiness PDF belongs to an invalidated pack and cannot be "
                    "served as current. Request historical=true or use the current pack.",
                    code="invalidated_artifact_download_refused",
                )
            historical_rendered = ReadinessPdfRenderer.render(
                pack=pack,
                case_code=aggregate.case_code,
                business_name=aggregate.business_name,
                language_code=art.language_code,
            )
            return (
                pack,
                StoredObjectData(
                    content=historical_rendered.pdf_bytes,
                    content_type="application/pdf",
                ),
                historical_rendered.filename,
            )
        return pack, data, art.filename

    def issue_readiness_pdf_signed_url(
        self,
        *,
        case_id: str,
        pack_id: str,
        principal: AuthPrincipal,
        storage: PrivateDocumentStorage,
        expires_in_seconds: int = 30,
    ) -> SignedDownloadUrl:
        """Issue short-lived signed URL for current validated readiness PDFs strictly."""
        aggregate, pack = self._require_authorized_pack(
            case_id=case_id,
            pack_id=pack_id,
            principal=principal,
            write=False,
        )
        art = self._validate_readiness_artifact_location(aggregate, pack)
        if pack.status == "invalidated":
            raise DomainValidationError(
                "Cannot issue a direct signed download URL for an invalidated readiness PDF.",
                code="invalidated_artifact_signed_url_forbidden",
            )
        return storage.create_signed_download_url(
            bucket=art.storage_bucket,
            object_path=art.storage_object_path,
            expires_in_seconds=expires_in_seconds,
        )

    def refuse_official_submission(
        self,
        *,
        case_id: str,
        principal: AuthPrincipal,
        requested_action: str = "official_submission_or_certification",
    ) -> None:
        """Explicitly refuse official approvals or submissions regardless of readiness state."""
        aggregate = self._repo.get_case(case_id, principal=principal)
        self._enforce_case_access(aggregate, principal, write=False)
        aggregate.audit_logs.append(
            AuditEventRecord(
                case_id=case_id,
                actor_user_id=principal.user_id,
                actor_role=principal.role.value,
                event_type="security_boundary",
                action="official_submission_refused",
                case_revision=aggregate.case_revision,
                detail={"requested_action": requested_action},
            )
        )
        self._repo.save_case_with_revision_check(
            aggregate,
            expected_revision=aggregate.case_revision,
            principal=principal,
        )
        raise UnauthorizedActionError(
            "RegReady AI cannot submit live government applications or issue official "
            "compliance approval or eligibility certification."
        )

    def start_escalation_review(
        self,
        *,
        case_id: str,
        escalation_id: str,
        principal: AuthPrincipal,
        expected_revision: int,
        reviewer_notes: str | None = None,
        idempotency_key: str | None = None,
    ) -> tuple[BusinessCaseAggregate, EscalationSummary]:
        """Assigned reviewer or admin begins active review of an escalation."""
        aggregate = self._repo.get_case(case_id, principal=principal)
        esc = self._select_escalation(aggregate, escalation_id)
        self._require_escalation_reviewer_or_admin(aggregate, esc, principal)

        is_replay, scoped_key, payload_hash = self._check_idempotency(
            aggregate,
            scope="escalation_start_review",
            idempotency_key=idempotency_key,
            payload={
                "expected_revision": expected_revision,
                "escalation_id": escalation_id,
                "reviewer_notes": reviewer_notes,
            },
        )
        if is_replay:
            return aggregate, esc

        if aggregate.case_revision != expected_revision:
            raise RevisionConflictError(expected_revision, aggregate.case_revision)

        AuthorityBridgeEngine.assert_safe_reviewer_text(reviewer_notes)
        AuthorityBridgeEngine.validate_transition(
            current_status=esc.status,
            target_status="in_review",
            actor_role=principal.role,
            action_name="start_review",
        )
        manifest = self._active_manifest()
        now_utc = datetime.now(UTC)
        prev_status = esc.status
        aggregate.case_revision += 1
        if scoped_key and payload_hash:
            aggregate.idempotency_keys_seen.append(scoped_key)
            aggregate.idempotency_payloads[scoped_key] = payload_hash

        esc.status = "in_review"
        if reviewer_notes is not None and reviewer_notes.strip():
            esc.reviewer_notes = reviewer_notes.strip()
        esc.case_revision = aggregate.case_revision
        esc.ruleset_version = manifest.ruleset_version
        esc.last_action_by = principal.user_id
        esc.last_action_at = now_utc
        esc.updated_at = now_utc
        esc.dossier = self._build_case_dossier(aggregate, esc, manifest=manifest)
        esc.decision_history.append(
            EscalationDecisionRecord(
                escalation_id=esc.escalation_id,
                case_id=aggregate.case_id,
                action_type=EscalationActionType.REVIEW_STARTED,
                from_status=prev_status,
                to_status="in_review",
                actor_user_id=principal.user_id,
                actor_role=principal.role.value,
                assigned_reviewer_id=esc.assigned_reviewer_id,
                summary=(
                    reviewer_notes.strip()
                    if reviewer_notes and reviewer_notes.strip()
                    else "Reviewer began active inspection."
                ),
                case_revision=aggregate.case_revision,
                ruleset_version=manifest.ruleset_version,
                created_at=now_utc,
            )
        )
        aggregate.audit_logs.append(
            AuditEventRecord(
                case_id=case_id,
                actor_user_id=principal.user_id,
                actor_role=principal.role.value,
                event_type="escalation_review_started",
                action="start_escalation_review",
                case_revision=aggregate.case_revision,
                detail={"escalation_id": esc.escalation_id},
            )
        )
        saved = self._repo.save_case_with_revision_check(
            aggregate,
            expected_revision=expected_revision,
            principal=principal,
        )
        saved_esc = self._select_escalation(saved, esc.escalation_id)
        return saved, saved_esc

    def request_escalation_clarification(
        self,
        *,
        case_id: str,
        escalation_id: str,
        principal: AuthPrincipal,
        expected_revision: int,
        requested_questions: list[str],
        reviewer_notes: str,
        idempotency_key: str | None = None,
    ) -> tuple[BusinessCaseAggregate, EscalationSummary]:
        """Return escalation to applicant with specific missing information requests."""
        aggregate = self._repo.get_case(case_id, principal=principal)
        esc = self._select_escalation(aggregate, escalation_id)
        self._require_escalation_reviewer_or_admin(aggregate, esc, principal)

        clean_questions = [q.strip() for q in requested_questions if q.strip()]
        clean_notes = reviewer_notes.strip()
        if not clean_questions or not clean_notes:
            raise DomainValidationError(
                "Clarification request requires non-empty notes and at least one question.",
                code="empty_clarification_request",
            )
        AuthorityBridgeEngine.assert_safe_reviewer_text(clean_notes)
        for q in clean_questions:
            AuthorityBridgeEngine.assert_safe_reviewer_text(q)

        is_replay, scoped_key, payload_hash = self._check_idempotency(
            aggregate,
            scope="escalation_request_clarification",
            idempotency_key=idempotency_key,
            payload={
                "expected_revision": expected_revision,
                "escalation_id": escalation_id,
                "requested_questions": clean_questions,
                "reviewer_notes": clean_notes,
            },
        )
        if is_replay:
            return aggregate, esc

        if aggregate.case_revision != expected_revision:
            raise RevisionConflictError(expected_revision, aggregate.case_revision)

        AuthorityBridgeEngine.validate_transition(
            current_status=esc.status,
            target_status="returned_to_user",
            actor_role=principal.role,
            action_name="request_clarification",
        )
        manifest = self._active_manifest()
        now_utc = datetime.now(UTC)
        prev_status = esc.status
        aggregate.case_revision += 1
        if scoped_key and payload_hash:
            aggregate.idempotency_keys_seen.append(scoped_key)
            aggregate.idempotency_payloads[scoped_key] = payload_hash

        esc.status = "returned_to_user"
        esc.requested_questions = clean_questions
        esc.reviewer_notes = clean_notes
        esc.case_revision = aggregate.case_revision
        esc.ruleset_version = manifest.ruleset_version
        esc.last_action_by = principal.user_id
        esc.last_action_at = now_utc
        esc.updated_at = now_utc
        esc.dossier = self._build_case_dossier(aggregate, esc, manifest=manifest)
        esc.decision_history.append(
            EscalationDecisionRecord(
                escalation_id=esc.escalation_id,
                case_id=aggregate.case_id,
                action_type=EscalationActionType.CLARIFICATION_REQUESTED,
                from_status=prev_status,
                to_status="returned_to_user",
                actor_user_id=principal.user_id,
                actor_role=principal.role.value,
                assigned_reviewer_id=esc.assigned_reviewer_id,
                summary=clean_notes,
                details={"requested_questions": clean_questions},
                case_revision=aggregate.case_revision,
                ruleset_version=manifest.ruleset_version,
                created_at=now_utc,
            )
        )
        aggregate.audit_logs.append(
            AuditEventRecord(
                case_id=case_id,
                actor_user_id=principal.user_id,
                actor_role=principal.role.value,
                event_type="escalation_clarification_requested",
                action="request_escalation_clarification",
                case_revision=aggregate.case_revision,
                detail={
                    "escalation_id": esc.escalation_id,
                    "question_count": len(clean_questions),
                },
            )
        )
        saved = self._repo.save_case_with_revision_check(
            aggregate,
            expected_revision=expected_revision,
            principal=principal,
        )
        saved_esc = self._select_escalation(saved, esc.escalation_id)
        return saved, saved_esc

    def respond_to_escalation(
        self,
        *,
        case_id: str,
        escalation_id: str,
        principal: AuthPrincipal,
        expected_revision: int,
        clarification_response: str,
        idempotency_key: str | None = None,
    ) -> tuple[BusinessCaseAggregate, EscalationSummary]:
        """Allow applicant owner (or admin) to respond when returned_to_user and re-evaluate."""
        aggregate = self._repo.get_case(case_id, principal=principal)
        if aggregate.owner_user_id != principal.user_id and principal.role != UserRole.ADMIN:
            raise UnauthorizedActionError(
                "Only the case owner or administrator may respond to a clarification request."
            )

        esc = self._select_escalation(aggregate, escalation_id)
        clean_response = clarification_response.strip()
        if not clean_response:
            raise DomainValidationError(
                "Clarification response cannot be empty.",
                code="empty_clarification_response",
            )
        inj_flagged, matched_patterns = screen_prompt_injection(clean_response)
        if inj_flagged:
            pats = ", ".join(matched_patterns)
            raise DomainValidationError(
                f"Response rejected due to unsafe instruction pattern ({pats}).",
                code="prompt_injection_rejected",
            )

        is_replay, scoped_key, payload_hash = self._check_idempotency(
            aggregate,
            scope="escalation_respond",
            idempotency_key=idempotency_key,
            payload={
                "expected_revision": expected_revision,
                "escalation_id": escalation_id,
                "clarification_response": clean_response,
            },
        )
        if is_replay:
            return aggregate, esc

        if aggregate.case_revision != expected_revision:
            raise RevisionConflictError(expected_revision, aggregate.case_revision)

        if esc.status != "returned_to_user":
            raise DomainValidationError(
                "Clarification response is only accepted when status is "
                f"'returned_to_user' (got '{esc.status}').",
                code="escalation_not_returned_to_user",
            )
        target_status = "in_review" if esc.assigned_reviewer_id else "open"
        AuthorityBridgeEngine.validate_transition(
            current_status=esc.status,
            target_status=target_status,
            actor_role=principal.role,
            action_name="applicant_respond",
        )
        manifest = self._active_manifest()
        now_utc = datetime.now(UTC)
        prev_status = esc.status
        aggregate.case_revision += 1
        if scoped_key and payload_hash:
            aggregate.idempotency_keys_seen.append(scoped_key)
            aggregate.idempotency_payloads[scoped_key] = payload_hash

        esc.status = target_status
        esc.clarification_response = clean_response
        esc.case_revision = aggregate.case_revision
        esc.ruleset_version = manifest.ruleset_version
        esc.last_action_by = principal.user_id
        esc.last_action_at = now_utc
        esc.updated_at = now_utc
        esc.decision_history.append(
            EscalationDecisionRecord(
                escalation_id=esc.escalation_id,
                case_id=aggregate.case_id,
                action_type=EscalationActionType.APPLICANT_RESPONDED,
                from_status=prev_status,
                to_status=target_status,
                actor_user_id=principal.user_id,
                actor_role=principal.role.value,
                assigned_reviewer_id=esc.assigned_reviewer_id,
                summary=clean_response[:300],
                details={"response_length": len(clean_response)},
                case_revision=aggregate.case_revision,
                ruleset_version=manifest.ruleset_version,
                created_at=now_utc,
            )
        )
        aggregate.audit_logs.append(
            AuditEventRecord(
                case_id=case_id,
                actor_user_id=principal.user_id,
                actor_role=principal.role.value,
                event_type="escalation_responded",
                action="respond_to_escalation",
                case_revision=aggregate.case_revision,
                detail={"escalation_id": esc.escalation_id, "target_status": target_status},
            )
        )
        self._invalidate_active_packs(
            aggregate,
            reason=f"Applicant escalation response at revision {aggregate.case_revision}",
        )
        self._run_evaluation_pass(
            aggregate,
            principal=principal,
            trigger_reason=f"escalation_response:{esc.escalation_id}",
        )
        saved = self._repo.save_case_with_revision_check(
            aggregate,
            expected_revision=expected_revision,
            principal=principal,
        )
        saved_esc = self._select_escalation(saved, esc.escalation_id)
        return saved, saved_esc

    def review_document_extraction_evidence(
        self,
        *,
        case_id: str,
        extraction_id: str,
        principal: AuthPrincipal,
        expected_revision: int,
        disposition: str,
        notes: str,
        escalation_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> BusinessCaseAggregate:
        """Record assigned-reviewer or admin disposition on a document extraction."""
        aggregate = self._repo.get_case(case_id, principal=principal)
        esc = self._select_escalation(aggregate, escalation_id)
        self._require_escalation_reviewer_or_admin(aggregate, esc, principal)

        allowed_dispositions = {"accepted", "disputed", "dismissed", "pending_review"}
        if disposition not in allowed_dispositions:
            raise DomainValidationError(
                f"Invalid extraction disposition '{disposition}'.",
                code="invalid_extraction_disposition",
            )
        clean_notes = notes.strip()
        if not clean_notes:
            raise DomainValidationError(
                "Evidence disposition notes are required.",
                code="empty_evidence_disposition_notes",
            )
        AuthorityBridgeEngine.assert_safe_reviewer_text(clean_notes)

        ext = next(
            (e for e in aggregate.document_extractions if e.extraction_id == extraction_id),
            None,
        )
        if ext is None:
            raise NotFoundDomainError(
                f"Document extraction '{extraction_id}' was not found on case '{case_id}'."
            )

        is_replay, scoped_key, payload_hash = self._check_idempotency(
            aggregate,
            scope="escalation_evidence_review",
            idempotency_key=idempotency_key,
            payload={
                "expected_revision": expected_revision,
                "escalation_id": escalation_id,
                "extraction_id": extraction_id,
                "disposition": disposition,
                "notes": clean_notes,
            },
        )
        if is_replay:
            return aggregate

        if aggregate.case_revision != expected_revision:
            raise RevisionConflictError(expected_revision, aggregate.case_revision)

        manifest = self._active_manifest()
        now_utc = datetime.now(UTC)
        prev_status = ext.reviewed_status
        aggregate.case_revision += 1
        if scoped_key and payload_hash:
            aggregate.idempotency_keys_seen.append(scoped_key)
            aggregate.idempotency_payloads[scoped_key] = payload_hash

        ext.reviewed_status = disposition
        ext.reviewed_by = principal.user_id
        ext.confidence_notes = clean_notes

        esc.case_revision = aggregate.case_revision
        esc.ruleset_version = manifest.ruleset_version
        esc.last_action_by = principal.user_id
        esc.last_action_at = now_utc
        esc.updated_at = now_utc
        esc.dossier = self._build_case_dossier(aggregate, esc, manifest=manifest)
        esc.decision_history.append(
            EscalationDecisionRecord(
                escalation_id=esc.escalation_id,
                case_id=aggregate.case_id,
                action_type=EscalationActionType.EVIDENCE_DISPOSITION,
                from_status=esc.status,
                to_status=esc.status,
                actor_user_id=principal.user_id,
                actor_role=principal.role.value,
                assigned_reviewer_id=esc.assigned_reviewer_id,
                summary=f"Extraction {extraction_id} -> {disposition}: {clean_notes}",
                details={
                    "extraction_id": extraction_id,
                    "previous_reviewed_status": prev_status,
                    "new_reviewed_status": disposition,
                },
                case_revision=aggregate.case_revision,
                ruleset_version=manifest.ruleset_version,
                created_at=now_utc,
            )
        )
        aggregate.audit_logs.append(
            AuditEventRecord(
                case_id=case_id,
                actor_user_id=principal.user_id,
                actor_role=principal.role.value,
                event_type="evidence_disposition_recorded",
                action="review_document_extraction_evidence",
                case_revision=aggregate.case_revision,
                detail={
                    "escalation_id": esc.escalation_id,
                    "extraction_id": extraction_id,
                    "disposition": disposition,
                },
            )
        )
        return self._repo.save_case_with_revision_check(
            aggregate,
            expected_revision=expected_revision,
            principal=principal,
        )

    def resolve_escalation(
        self,
        *,
        case_id: str,
        escalation_id: str,
        principal: AuthPrincipal,
        expected_revision: int,
        outcome: EscalationResolutionOutcome,
        reviewer_notes: str,
        cited_source_ids: list[str] | None = None,
        cited_clause_refs: list[str] | None = None,
        recommended_next_steps: list[str] | None = None,
        knowledge_repo=None,
        idempotency_key: str | None = None,
    ) -> tuple[BusinessCaseAggregate, EscalationSummary]:
        """Resolve an escalation within boundaries and re-evaluate deterministically."""
        aggregate = self._repo.get_case(case_id, principal=principal)
        esc = self._select_escalation(aggregate, escalation_id)
        self._require_escalation_reviewer_or_admin(aggregate, esc, principal)

        clean_notes = reviewer_notes.strip()
        if not clean_notes:
            raise DomainValidationError(
                "Reviewer resolution notes are required.",
                code="empty_resolution_notes",
            )
        inj_flagged, matched_patterns = screen_prompt_injection(clean_notes)
        if inj_flagged:
            pats = ", ".join(matched_patterns)
            raise DomainValidationError(
                f"Resolution notes rejected due to unsafe instructions ({pats}).",
                code="prompt_injection_rejected",
            )
        next_steps = [s.strip() for s in (recommended_next_steps or []) if s.strip()]
        for step_text in next_steps:
            AuthorityBridgeEngine.assert_safe_reviewer_text(step_text)

        source_ids = [s.strip() for s in (cited_source_ids or []) if s.strip()]
        clause_refs = [c.strip() for c in (cited_clause_refs or []) if c.strip()]

        is_replay, scoped_key, payload_hash = self._check_idempotency(
            aggregate,
            scope="escalation_resolve",
            idempotency_key=idempotency_key,
            payload={
                "expected_revision": expected_revision,
                "escalation_id": escalation_id,
                "outcome": outcome.value,
                "reviewer_notes": clean_notes,
                "cited_source_ids": source_ids,
                "cited_clause_refs": clause_refs,
                "recommended_next_steps": next_steps,
            },
        )
        if is_replay:
            return aggregate, esc

        if aggregate.case_revision != expected_revision:
            raise RevisionConflictError(expected_revision, aggregate.case_revision)

        AuthorityBridgeEngine.validate_transition(
            current_status=esc.status,
            target_status="resolved",
            actor_role=principal.role,
            action_name="resolve_escalation",
        )

        # Deterministic case boundary checks before resolving
        snapshot = aggregate.latest_evaluation
        ledger_items = snapshot.ledger_items if snapshot else []
        latest_pack = aggregate.packs[-1] if aggregate.packs else None
        has_unmet_mandatory = any(
            item.applicability == RequirementApplicability.APPLICABLE
            and item.fulfilment_status == RequirementFulfilment.UNMET
            for item in ledger_items
        )
        has_unresolved_conflicts = (
            any(
                fv.verification_status == FactVerificationStatus.CONFLICTING
                or any(c.resolution_status == "unresolved" for c in fv.open_contradictions)
                for fv in aggregate.facts.values()
            )
            or any(
                ext.reviewed_status in {"pending_review", "disputed"} and bool(ext.discrepancies)
                for ext in aggregate.document_extractions
            )
        )
        has_missing_mandatory_evidence = bool(
            latest_pack.missing_evidence if latest_pack else False
        ) or any(
            item.applicability == RequirementApplicability.APPLICABLE
            and item.fulfilment_status == RequirementFulfilment.MISSING
            for item in ledger_items
        )

        # Verify SourceVault citations against authoritative active sources
        require_source_support = outcome in {
            EscalationResolutionOutcome.CLARIFICATION_PROVIDED_RE_EVALUATE,
            EscalationResolutionOutcome.EVIDENCE_ACCEPTED_CONTINUE,
        }
        cited_sources_verified = False
        if source_ids:
            if knowledge_repo is not None:
                active_sources = {
                    s.source_id: s
                    for s in knowledge_repo.list_sources(principal=principal)
                    if s.journey_code == aggregate.journey_id
                    and s.is_synthetic == aggregate.is_synthetic
                    and s.review_status.value == "active"
                    and s.permitted_use.value != "external_research_non_runtime"
                }
                if all(sid in active_sources for sid in source_ids):
                    if clause_refs:
                        available_clauses = {
                            cl.clause_ref
                            for sid in source_ids
                            for cl in knowledge_repo.list_clauses(sid, principal=principal)
                        }
                        cited_sources_verified = all(cr in available_clauses for cr in clause_refs)
                    else:
                        cited_sources_verified = True
            elif latest_pack:
                pack_source_ids = {c.source_id for c in latest_pack.cited_sources}
                cited_sources_verified = all(sid in pack_source_ids for sid in source_ids)
            if not cited_sources_verified:
                raise DomainValidationError(
                    "One or more cited_source_ids are not active, approved, or permitted for "
                    "this journey and environment.",
                    code="unsupported_reviewer_resolution",
                )
        elif (
            require_source_support
            and knowledge_repo is None
            and latest_pack
            and latest_pack.cited_sources
        ):
            cited_sources_verified = True

        AuthorityBridgeEngine.validate_resolution_authority(
            outcome=outcome,
            reviewer_notes=clean_notes,
            has_unmet_mandatory_condition=has_unmet_mandatory,
            has_unresolved_conflicts=has_unresolved_conflicts,
            has_missing_mandatory_evidence=has_missing_mandatory_evidence,
            cited_sources_verified=cited_sources_verified,
            require_source_support=require_source_support,
        )

        manifest = self._active_manifest()
        now_utc = datetime.now(UTC)
        prev_status = esc.status
        aggregate.case_revision += 1
        if scoped_key and payload_hash:
            aggregate.idempotency_keys_seen.append(scoped_key)
            aggregate.idempotency_payloads[scoped_key] = payload_hash

        decision_payload = {
            "outcome": outcome.value,
            "cited_source_ids": source_ids,
            "cited_clause_refs": clause_refs,
            "recommended_next_steps": [
                s.strip() for s in (recommended_next_steps or []) if s.strip()
            ],
        }
        esc.status = "resolved"
        esc.reviewer_notes = clean_notes
        esc.decision_json = decision_payload
        esc.resolved_by = principal.user_id
        esc.resolved_at = now_utc
        esc.case_revision = aggregate.case_revision
        esc.ruleset_version = manifest.ruleset_version
        esc.last_action_by = principal.user_id
        esc.last_action_at = now_utc
        esc.updated_at = now_utc
        esc.decision_history.append(
            EscalationDecisionRecord(
                escalation_id=esc.escalation_id,
                case_id=aggregate.case_id,
                action_type=EscalationActionType.RESOLVED,
                from_status=prev_status,
                to_status="resolved",
                actor_user_id=principal.user_id,
                actor_role=principal.role.value,
                assigned_reviewer_id=esc.assigned_reviewer_id,
                summary=clean_notes,
                details=decision_payload,
                case_revision=aggregate.case_revision,
                ruleset_version=manifest.ruleset_version,
                created_at=now_utc,
            )
        )
        aggregate.audit_logs.append(
            AuditEventRecord(
                case_id=case_id,
                actor_user_id=principal.user_id,
                actor_role=principal.role.value,
                event_type="escalation_resolved",
                action="resolve_escalation",
                case_revision=aggregate.case_revision,
                detail={
                    "escalation_id": esc.escalation_id,
                    "outcome": outcome.value,
                    "cited_source_ids": source_ids,
                },
            )
        )
        self._invalidate_active_packs(
            aggregate,
            reason=f"Escalation {esc.escalation_id} resolved at revision {aggregate.case_revision}",
        )
        self._run_evaluation_pass(
            aggregate,
            principal=principal,
            trigger_reason=f"escalation_resolved:{esc.escalation_id}",
            auto_escalate=False,
        )
        esc.dossier = self._build_case_dossier(aggregate, esc, manifest=manifest)
        saved = self._repo.save_case_with_revision_check(
            aggregate,
            expected_revision=expected_revision,
            principal=principal,
        )
        saved_esc = self._select_escalation(saved, esc.escalation_id)
        return saved, saved_esc

    def reopen_escalation(
        self,
        *,
        case_id: str,
        escalation_id: str,
        principal: AuthPrincipal,
        expected_revision: int,
        reason: str,
        idempotency_key: str | None = None,
    ) -> tuple[BusinessCaseAggregate, EscalationSummary]:
        """Admin-only explicit reopen of a previously resolved escalation."""
        if principal.role != UserRole.ADMIN:
            raise UnauthorizedActionError("Only administrators may reopen resolved escalations.")
        aggregate = self._repo.get_case(case_id, principal=principal)
        esc = self._select_escalation(aggregate, escalation_id)
        clean_reason = reason.strip()
        if not clean_reason:
            raise DomainValidationError(
                "A reason is required to reopen an escalation.",
                code="empty_reopen_reason",
            )
        AuthorityBridgeEngine.assert_safe_reviewer_text(clean_reason)

        is_replay, scoped_key, payload_hash = self._check_idempotency(
            aggregate,
            scope="escalation_reopen",
            idempotency_key=idempotency_key,
            payload={
                "expected_revision": expected_revision,
                "escalation_id": escalation_id,
                "reason": clean_reason,
            },
        )
        if is_replay:
            return aggregate, esc

        if aggregate.case_revision != expected_revision:
            raise RevisionConflictError(expected_revision, aggregate.case_revision)

        AuthorityBridgeEngine.validate_transition(
            current_status=esc.status,
            target_status="in_review",
            actor_role=principal.role,
            action_name="reopen_escalation",
        )
        manifest = self._active_manifest()
        now_utc = datetime.now(UTC)
        prev_status = esc.status
        aggregate.case_revision += 1
        if scoped_key and payload_hash:
            aggregate.idempotency_keys_seen.append(scoped_key)
            aggregate.idempotency_payloads[scoped_key] = payload_hash

        prior_resolved_by = esc.resolved_by
        prior_resolved_at = esc.resolved_at.isoformat() if esc.resolved_at else None
        esc.status = "in_review"
        esc.resolved_by = None
        esc.resolved_at = None
        esc.reviewer_notes = f"Reopened: {clean_reason}"
        esc.case_revision = aggregate.case_revision
        esc.ruleset_version = manifest.ruleset_version
        esc.last_action_by = principal.user_id
        esc.last_action_at = now_utc
        esc.updated_at = now_utc
        esc.decision_history.append(
            EscalationDecisionRecord(
                escalation_id=esc.escalation_id,
                case_id=aggregate.case_id,
                action_type=EscalationActionType.REOPENED,
                from_status=prev_status,
                to_status="in_review",
                actor_user_id=principal.user_id,
                actor_role=principal.role.value,
                assigned_reviewer_id=esc.assigned_reviewer_id,
                summary=clean_reason,
                details={
                    "prior_resolved_by": prior_resolved_by,
                    "prior_resolved_at": prior_resolved_at,
                },
                case_revision=aggregate.case_revision,
                ruleset_version=manifest.ruleset_version,
                created_at=now_utc,
            )
        )
        aggregate.audit_logs.append(
            AuditEventRecord(
                case_id=case_id,
                actor_user_id=principal.user_id,
                actor_role=principal.role.value,
                event_type="escalation_reopened",
                action="reopen_escalation",
                case_revision=aggregate.case_revision,
                detail={"escalation_id": esc.escalation_id, "reason": clean_reason},
            )
        )
        self._invalidate_active_packs(
            aggregate,
            reason=f"Escalation {esc.escalation_id} reopened at revision {aggregate.case_revision}",
        )
        self._run_evaluation_pass(
            aggregate,
            principal=principal,
            trigger_reason=f"escalation_reopened:{esc.escalation_id}",
        )
        esc.dossier = self._build_case_dossier(aggregate, esc, manifest=manifest)
        saved = self._repo.save_case_with_revision_check(
            aggregate,
            expected_revision=expected_revision,
            principal=principal,
        )
        saved_esc = self._select_escalation(saved, esc.escalation_id)
        return saved, saved_esc

    def list_reviewer_queue(
        self,
        *,
        principal: AuthPrincipal,
        status: str | None = None,
        trigger_reason: str | None = None,
        search: str | None = None,
    ) -> list[ReviewerQueueItem]:
        """Return strictly scoped escalations for reviewers (assigned) and admins (all)."""
        return self._repo.list_reviewer_queue(
            principal=principal,
            status=status,
            trigger_reason=trigger_reason,
            search=search,
        )

    def get_reviewer_case_detail(
        self,
        *,
        case_id: str,
        principal: AuthPrincipal,
    ) -> tuple[BusinessCaseAggregate, list[EscalationDossierPacket]]:
        """Load case and sanitized dossiers strictly for assigned reviewers or admins."""
        if principal.role not in {UserRole.REVIEWER, UserRole.ADMIN}:
            raise UnauthorizedActionError(
                "Only assigned reviewers or administrators may inspect reviewer case details."
            )
        aggregate = self._repo.get_case(case_id, principal=principal)
        self._enforce_case_access(aggregate, principal, write=False)
        dossiers = [
            esc.dossier
            if esc.dossier is not None
            else self._build_case_dossier(aggregate, esc)
            for esc in aggregate.escalations
        ]
        return aggregate, dossiers
