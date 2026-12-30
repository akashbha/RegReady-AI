"""AuthorityBridge domain engine: deterministic escalation lifecycle, dossier & authority guards.

Reviewers act strictly as simulated expert clarification facilitators—never as government
officials—and cannot override deterministic rules, bypass mandatory requirements, mutate
confirmed facts silently, or issue compliance certifications.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from app.core.exceptions import DomainValidationError, UnauthorizedActionError
from app.core.security import UserRole
from app.modules.business_context import BusinessFactRecord, ConfirmationStatus
from app.modules.readiness_pack import SYNTHETIC_WATERMARK_TEXT, assert_no_prohibited_claims


class EscalationTriggerReason(StrEnum):
    """Deterministic causes for routing a case to a human reviewer."""

    AMBIGUOUS_REQUIREMENT = "ambiguous_requirement"
    CONFLICTING_EVIDENCE = "conflicting_evidence"
    UNMET_CONDITION = "unmet_condition"
    PROMPT_INJECTION_OR_POLICY = "prompt_injection_or_policy"
    USER_REQUESTED = "user_requested"


class EscalationStatus(StrEnum):
    """Validated Phase 6 escalation lifecycle states."""

    OPEN = "open"
    IN_REVIEW = "in_review"
    RETURNED_TO_USER = "returned_to_user"
    RESOLVED = "resolved"


class EscalationActionType(StrEnum):
    """Auditable append-only decision and transition event types."""

    ESCALATED = "escalated"
    ASSIGNED = "assigned"
    REASSIGNED = "reassigned"
    UNASSIGNED = "unassigned"
    REVIEW_STARTED = "review_started"
    CLARIFICATION_REQUESTED = "clarification_requested"
    APPLICANT_RESPONDED = "applicant_responded"
    EVIDENCE_DISPOSITION = "evidence_disposition"
    RESOLVED = "resolved"
    REOPENED = "reopened"


class EscalationResolutionOutcome(StrEnum):
    """Permitted non-governmental reviewer resolution dispositions."""

    CLARIFICATION_PROVIDED_RE_EVALUATE = "clarification_provided_re_evaluate"
    EVIDENCE_ACCEPTED_CONTINUE = "evidence_accepted_continue"
    EVIDENCE_DISCREPANCY_CONFIRMED = "evidence_discrepancy_confirmed"
    MANDATORY_CONDITION_REMAINS_UNMET = "mandatory_condition_remains_unmet"
    MANUAL_EXPERT_GUIDANCE_ISSUED = "manual_expert_guidance_issued"


class EscalationDecisionRecord(BaseModel):
    """Immutable append-only record of a single reviewer, admin, or applicant escalation action."""

    decision_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    escalation_id: str
    case_id: str
    action_type: EscalationActionType
    from_status: str | None = None
    to_status: str | None = None
    actor_user_id: str
    actor_role: str
    assigned_reviewer_id: str | None = None
    summary: str
    details: dict[str, Any] = Field(default_factory=dict)
    case_revision: int = 0
    ruleset_version: str = "1.0.0-synthetic"
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class EscalationDossierFactItem(BaseModel):
    """Sanitized confirmed business fact summary for reviewer handoff."""

    fact_key: str
    normalized_value: Any
    units: str | None = None
    currency: str | None = None
    version_no: int
    version_id: str
    verification_status: str
    source_evidence_ref: str


class EscalationDossierConflictItem(BaseModel):
    """Sanitized conflicting fact or extraction discrepancy summary."""

    source: str  # 'business_fact' | 'document_extraction'
    field_key: str
    existing_value: str
    conflicting_value: str
    description: str


class EscalationDossierRequirementItem(BaseModel):
    """Applicable or unresolved regulatory requirement summary."""

    requirement_code: str
    title: str
    applicability: str
    fulfilment: str
    reason: str
    source_reference: str
    clause_reference: str


class EscalationDossierCitationItem(BaseModel):
    """Exact grounded regulatory source citation."""

    source_id: str | None = None
    source_code: str
    source_version: str
    clause_ref: str
    page_number: int | None = None


class EscalationDossierEdgeItem(BaseModel):
    """Relevant EvidenceGraph edge summary connecting facts, docs, rules & requirements."""

    from_node: str
    relationship: str
    to_node: str


class EscalationDossierPacket(BaseModel):
    """Structured sanitized reviewer handoff dossier without raw audio or confidential files."""

    case_id: str
    case_code: str
    business_name: str
    journey_id: str
    is_synthetic: bool = True
    watermark_text: str = SYNTHETIC_WATERMARK_TEXT
    escalation_id: str
    trigger_reason: EscalationTriggerReason
    summary: str
    status: str
    confirmed_facts: list[EscalationDossierFactItem] = Field(default_factory=list)
    unconfirmed_fact_keys: list[str] = Field(default_factory=list)
    conflicting_evidence: list[EscalationDossierConflictItem] = Field(default_factory=list)
    applicable_requirements: list[EscalationDossierRequirementItem] = Field(default_factory=list)
    supporting_citations: list[EscalationDossierCitationItem] = Field(default_factory=list)
    missing_documents: list[str] = Field(default_factory=list)
    previous_decisions: list[dict[str, Any]] = Field(default_factory=list)
    evidence_graph_links: list[EscalationDossierEdgeItem] = Field(default_factory=list)
    case_revision: int = 0
    ruleset_version: str = "1.0.0-synthetic"
    requested_questions: list[str] = Field(default_factory=list)
    permitted_next_actions: list[str] = Field(default_factory=list)
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    def for_review(
        self, case_id: str, revision: int, facts: dict[str, BusinessFactRecord]
    ) -> EscalationDossierPacket:
        """Reclassify legacy same-revision dossiers without rewriting historical records."""
        if self.case_id != case_id or self.case_revision != revision:
            return self
        keys = [item.fact_key for item in self.confirmed_facts] + self.unconfirmed_fact_keys
        confirmed, pending = AuthorityBridgeEngine.review_facts(facts, keys)
        return self.model_copy(
            update={"confirmed_facts": confirmed, "unconfirmed_fact_keys": pending}
        )


class EscalationSummary(BaseModel):
    """Structured escalation state & handoff packet for Reviewer Workspace and Escalation UI."""

    escalation_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    case_id: str
    trigger_reason: EscalationTriggerReason
    summary: str
    unresolved_items: list[str] = Field(default_factory=list)
    status: str = EscalationStatus.OPEN.value
    assigned_reviewer_id: str | None = None
    reviewer_notes: str | None = None
    decision_json: dict[str, Any] | None = None
    requested_questions: list[str] = Field(default_factory=list)
    clarification_response: str | None = None
    dossier: EscalationDossierPacket | None = None
    decision_history: list[EscalationDecisionRecord] = Field(default_factory=list)
    case_revision: int = 0
    ruleset_version: str = "1.0.0-synthetic"
    resolved_by: str | None = None
    resolved_at: datetime | None = None
    last_action_by: str | None = None
    last_action_at: datetime | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


_ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    EscalationStatus.OPEN.value: {
        EscalationStatus.OPEN.value,
        EscalationStatus.IN_REVIEW.value,
        EscalationStatus.RETURNED_TO_USER.value,
    },
    EscalationStatus.IN_REVIEW.value: {
        EscalationStatus.IN_REVIEW.value,
        EscalationStatus.RETURNED_TO_USER.value,
        EscalationStatus.RESOLVED.value,
        EscalationStatus.OPEN.value,
    },
    EscalationStatus.RETURNED_TO_USER.value: {
        EscalationStatus.RETURNED_TO_USER.value,
        EscalationStatus.IN_REVIEW.value,
        EscalationStatus.OPEN.value,
    },
    EscalationStatus.RESOLVED.value: {
        EscalationStatus.IN_REVIEW.value,  # Explicit admin reopen only
    },
}


class AuthorityBridgeEngine:
    """Deterministic validation, trigger generation, dossier assembly & authority guards."""

    @staticmethod
    def assert_safe_reviewer_text(text: str | None) -> None:
        """Block prohibited compliance certification or government approval claims."""
        if not text:
            return
        import re

        assert_no_prohibited_claims(text)
        # Allow narrowly defined explicit negative synthetic disclaimers only.
        # Affirmative or mixed sentences containing prohibited claims remain rejected.
        sanitized = re.sub(
            r"\b(?:does not|do not|is not|not an?|never|no)\s+"
            r"(?:constitute\s+|represent\s+|imply\s+|grant\s+|provide\s+)?"
            r"(?:official\s+government\s+approval|official\s+approval|government\s+approval)\b",
            "",
            text,
            flags=re.IGNORECASE,
        )
        low = sanitized.lower()
        extra_blocked = (
            "official approval",
            "government approval",
            "legally binding compliance",
            "portal filing approved",
            "override deterministic rule",
            "waive mandatory requirement",
        )
        for phrase in extra_blocked:
            if phrase in low:
                raise DomainValidationError(
                    f"Reviewer note violates AuthorityBridge boundary: '{phrase}' is prohibited.",
                    code="prohibited_authority_claim",
                )

    @staticmethod
    def validate_transition(
        *,
        current_status: str,
        target_status: str,
        actor_role: UserRole,
        action_name: str,
    ) -> None:
        """Enforce deterministic lifecycle transitions and role-scoped permissions."""
        allowed = _ALLOWED_TRANSITIONS.get(current_status, set())
        if target_status not in allowed:
            raise DomainValidationError(
                f"Invalid escalation transition '{current_status}' -> '{target_status}' "
                f"for action '{action_name}'.",
                code="invalid_escalation_transition",
            )
        if current_status == EscalationStatus.RESOLVED.value and actor_role != UserRole.ADMIN:
            raise UnauthorizedActionError(
                "Resolved escalations are immutable; only an administrator may reopen."
            )
        if (
            target_status == EscalationStatus.RESOLVED.value
            and actor_role not in {UserRole.REVIEWER, UserRole.ADMIN}
        ):
            raise UnauthorizedActionError(
                "Only an assigned reviewer or admin may resolve escalations."
            )

    @staticmethod
    def validate_resolution_authority(
        *,
        outcome: EscalationResolutionOutcome,
        reviewer_notes: str,
        has_unmet_mandatory_condition: bool,
        has_unresolved_conflicts: bool,
        has_missing_mandatory_evidence: bool,
        cited_sources_verified: bool,
        require_source_support: bool,
    ) -> None:
        """Prevent reviewers from overriding deterministic unmet rules or lacking sources."""
        AuthorityBridgeEngine.assert_safe_reviewer_text(reviewer_notes)
        if require_source_support and not cited_sources_verified:
            raise DomainValidationError(
                "Unsupported resolution rejected: regulatory clarification requires valid, active "
                "SourceVault citations matching this environment.",
                code="unsupported_reviewer_resolution",
            )
        if has_unmet_mandatory_condition and outcome in {
            EscalationResolutionOutcome.CLARIFICATION_PROVIDED_RE_EVALUATE,
            EscalationResolutionOutcome.EVIDENCE_ACCEPTED_CONTINUE,
        }:
            raise DomainValidationError(
                "Reviewers cannot override deterministic unmet mandatory conditions or declare "
                "requirements fulfilled without valid supporting facts.",
                code="cannot_override_unmet_mandatory_rule",
            )
        if (
            has_unresolved_conflicts
            and outcome == EscalationResolutionOutcome.EVIDENCE_ACCEPTED_CONTINUE
        ):
            raise DomainValidationError(
                "Cannot accept evidence to continue while unresolved fact or document "
                "contradictions remain; confirm applicant correction or confirm discrepancy.",
                code="unresolved_conflicts_block_continue",
            )
        if (
            has_missing_mandatory_evidence
            and outcome == EscalationResolutionOutcome.EVIDENCE_ACCEPTED_CONTINUE
        ):
            raise DomainValidationError(
                "Cannot mark evidence accepted while mandatory supporting facts or evidence "
                "are missing.",
                code="missing_evidence_blocks_continue",
            )

    @staticmethod
    def permitted_next_actions(
        *,
        status: str,
        trigger_reason: EscalationTriggerReason,
        missing_documents: list[str],
        unresolved_conflicts_count: int,
    ) -> list[str]:
        """Determine honest non-certifying next actions based on state."""
        actions: list[str] = []
        if status == EscalationStatus.OPEN.value:
            actions.append("Admin assigns a reviewer; reviewer opens and starts review.")
        elif status == EscalationStatus.IN_REVIEW.value:
            if unresolved_conflicts_count > 0:
                actions.append("Inspect conflicting evidence and request applicant confirmation.")
            if missing_documents:
                actions.append(
                    f"Request missing supporting document(s): {', '.join(missing_documents)}."
                )
            actions.append(
                "Issue source-grounded clarification guidance or record deterministic resolution."
            )
        elif status == EscalationStatus.RETURNED_TO_USER.value:
            actions.append(
                "Applicant submits clarification response, voice/text answer, or missing documents."
            )
        elif status == EscalationStatus.RESOLVED.value:
            if trigger_reason == EscalationTriggerReason.UNMET_CONDITION:
                actions.append(
                    "Mandatory condition remains deterministically unmet; readiness cannot certify."
                )
            else:
                actions.append(
                    "Proceed to deterministic rule re-evaluation and readiness pack inspection."
                )
        return actions

    @staticmethod
    def review_facts(
        facts: dict[str, BusinessFactRecord], keys: list[str]
    ) -> tuple[list[EscalationDossierFactItem], list[str]]:
        """Keep confirmed No answers separate from missing or unconfirmed responses."""
        confirmed_facts: list[EscalationDossierFactItem] = []
        unconfirmed_keys: list[str] = []
        for fkey in sorted(keys):
            rec = facts.get(fkey)
            cur = rec.current_version() if rec else None
            if cur is None:
                unconfirmed_keys.append(fkey)
                continue
            if cur.confirmation_status in {
                ConfirmationStatus.CONFIRMED,
                ConfirmationStatus.CONFIRMED_NEGATIVE,
            } and cur.normalized_value is not None:
                confirmed_facts.append(
                    EscalationDossierFactItem(
                        fact_key=fkey,
                        normalized_value=cur.normalized_value,
                        units=cur.units,
                        currency=cur.currency,
                        version_no=cur.version_no,
                        version_id=cur.version_id,
                        verification_status=cur.verification_status.value,
                        source_evidence_ref=cur.source_evidence_ref,
                    )
                )
            else:
                unconfirmed_keys.append(fkey)
        return confirmed_facts, unconfirmed_keys

    @classmethod
    def build_dossier(
        cls,
        *,
        escalation: EscalationSummary,
        case_code: str,
        business_name: str,
        journey_id: str,
        ruleset_version: str,
        case_revision: int,
        facts: dict[str, Any],
        fact_schemas: dict[str, Any],
        contradictions: list[Any],
        document_extractions: list[Any],
        ledger_items: list[Any],
        packs: list[Any],
        evidence_edges: list[Any],
        missing_documents: list[str],
        requested_questions: list[str] | None = None,
    ) -> EscalationDossierPacket:
        """Assemble a sanitized reviewer dossier omitting raw transcripts & document binaries."""
        confirmed_facts, unconfirmed_keys = cls.review_facts(facts, list(fact_schemas))

        conflicts: list[EscalationDossierConflictItem] = [
            EscalationDossierConflictItem(
                source="business_fact",
                field_key=c.fact_key,
                existing_value=str(c.existing_value),
                conflicting_value=str(c.conflicting_value),
                description=f"Contradictory fact versions recorded ({c.resolution_status}).",
            )
            for c in contradictions
            if getattr(c, "resolution_status", "unresolved") == "unresolved"
        ]
        for ext in document_extractions:
            if getattr(ext, "reviewed_status", "pending_review") in {"accepted", "dismissed"}:
                continue
            for disc in getattr(ext, "discrepancies", []):
                conflicts.append(
                    EscalationDossierConflictItem(
                        source="document_extraction",
                        field_key=disc.field_key,
                        existing_value=str(disc.spoken_value),
                        conflicting_value=str(disc.document_value),
                        description=str(disc.description),
                    )
                )

        req_items: list[EscalationDossierRequirementItem] = [
            EscalationDossierRequirementItem(
                requirement_code=item.requirement_code,
                title=item.title,
                applicability=item.applicability.value,
                fulfilment=item.fulfilment_status.value,
                reason=item.rationale,
                source_reference=item.source_reference,
                clause_reference=item.clause_reference,
            )
            for item in ledger_items
            if item.applicability.value in {"applicable", "conditional", "unresolved"}
        ]

        citations_seen: set[tuple[str, str, str]] = set()
        citations: list[EscalationDossierCitationItem] = []
        for p in reversed(packs):
            for c in getattr(p, "cited_sources", []):
                key = (c.source_code, c.source_version, c.clause_ref)
                if key not in citations_seen:
                    citations_seen.add(key)
                    citations.append(
                        EscalationDossierCitationItem(
                            source_id=getattr(c, "source_id", None),
                            source_code=str(getattr(c, "source_code", "")),
                            source_version=str(getattr(c, "source_version", "")),
                            clause_ref=str(getattr(c, "clause_ref", "")),
                            page_number=getattr(c, "page_number", None),
                        )
                    )
            if citations:
                break
        for item in ledger_items:
            key = (item.source_reference, ruleset_version, item.clause_reference)
            if key not in citations_seen:
                citations_seen.add(key)
                citations.append(
                    EscalationDossierCitationItem(
                        source_id=None,
                        source_code=item.source_reference,
                        source_version=ruleset_version,
                        clause_ref=item.clause_reference,
                    )
                )

        prev_decisions: list[dict[str, Any]] = [
            {
                "pack_id": p.pack_id,
                "version_no": p.version_no,
                "status": p.status,
                "readiness_outcome": p.readiness_outcome.value,
                "case_revision": p.case_revision,
            }
            for p in packs[-3:]
        ]
        for dh in escalation.decision_history[-5:]:
            prev_decisions.append(
                {
                    "decision_id": dh.decision_id,
                    "action_type": dh.action_type.value,
                    "to_status": dh.to_status,
                    "summary": dh.summary,
                    "case_revision": dh.case_revision,
                }
            )

        edges = [
            EscalationDossierEdgeItem(
                from_node=str(e.from_id),
                relationship=str(e.relationship),
                to_node=str(e.to_id),
            )
            for e in evidence_edges[:40]
        ]

        q_list = list(
            requested_questions
            if requested_questions is not None
            else escalation.requested_questions
        )
        return EscalationDossierPacket(
            case_id=escalation.case_id,
            case_code=case_code,
            business_name=business_name,
            journey_id=journey_id,
            is_synthetic=True,
            watermark_text=SYNTHETIC_WATERMARK_TEXT,
            escalation_id=escalation.escalation_id,
            trigger_reason=escalation.trigger_reason,
            summary=escalation.summary,
            status=escalation.status,
            confirmed_facts=confirmed_facts,
            unconfirmed_fact_keys=unconfirmed_keys,
            conflicting_evidence=conflicts,
            applicable_requirements=req_items,
            supporting_citations=citations,
            missing_documents=list(missing_documents),
            previous_decisions=prev_decisions,
            evidence_graph_links=edges,
            case_revision=case_revision,
            ruleset_version=ruleset_version,
            requested_questions=q_list,
            permitted_next_actions=cls.permitted_next_actions(
                status=escalation.status,
                trigger_reason=escalation.trigger_reason,
                missing_documents=missing_documents,
                unresolved_conflicts_count=len(conflicts),
            ),
        )
