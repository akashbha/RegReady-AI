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
    ReadinessPdfArtifactMeta,
    StructuredDecisionPack,
    _canonical_uuid_segment,
    build_readiness_pdf_object_path,
)
from app.modules.readiness_pack.pdf_renderer import ReadinessPdfRenderer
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

    def assign_escalation_reviewer(
        self,
        *,
        case_id: str,
        principal: AuthPrincipal,
        assigned_reviewer_id: str | None,
    ) -> BusinessCaseAggregate:
        """Admin-only assignment or removal of a specific reviewer UUID on an escalated case."""
        if principal.role != UserRole.ADMIN:
            raise UnauthorizedActionError("Only administrators can assign escalation reviewers.")
        aggregate = self._repo.get_case(case_id, principal=principal)
        if not aggregate.escalations:
            raise DomainValidationError(
                "Case has no active escalation items to assign.",
                code="no_escalations_to_assign",
            )
        for esc in aggregate.escalations:
            esc.assigned_reviewer_id = assigned_reviewer_id
            esc.status = "in_review" if assigned_reviewer_id else "open"
        aggregate.audit_logs.append(
            AuditEventRecord(
                case_id=case_id,
                actor_user_id=principal.user_id,
                actor_role=principal.role.value,
                event_type="escalation_assigned",
                action="assign_reviewer" if assigned_reviewer_id else "unassign_reviewer",
                case_revision=aggregate.case_revision,
                detail={"assigned_reviewer_id": assigned_reviewer_id},
            )
        )
        return self._repo.save_case_with_revision_check(
            aggregate,
            expected_revision=aggregate.case_revision,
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
