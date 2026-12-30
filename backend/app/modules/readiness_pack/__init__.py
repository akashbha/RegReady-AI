"""Readiness Decision Engine: structured decision packs, watermarks, and safety checks."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from app.core.exceptions import DomainValidationError
from app.modules.business_context import BusinessFactRecord, FactVerificationStatus
from app.modules.evidence_graph import EvidenceGraphSnapshot
from app.modules.minimum_question import QuestionPlanResult
from app.modules.regulatory_ledger import (
    LedgerRequirementState,
    RequirementApplicability,
    RequirementFulfilment,
)

SYNTHETIC_WATERMARK_TEXT = "SYNTHETIC PROTOTYPE - NOT FOR OFFICIAL SUBMISSION"

PROHIBITED_CERTIFICATION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bofficially\s+approved\b", re.IGNORECASE),
    re.compile(r"\bcompliance\s+certified\b", re.IGNORECASE),
    re.compile(r"\bcertified\s+compliant\b", re.IGNORECASE),
    re.compile(r"\bguaranteed\s+eligible\b", re.IGNORECASE),
    re.compile(r"\bgovernment\s+certified\b", re.IGNORECASE),
    re.compile(r"\blegally\s+certified\s+eligible\b", re.IGNORECASE),
)


class PackType(StrEnum):
    """Supported deterministic output pack types."""

    READINESS_REPORT = "readiness_report"
    MOCK_APPLICATION = "mock_application"
    ESCALATION_DOSSIER = "escalation_dossier"


class ReadinessOutcome(StrEnum):
    """Exact deterministic case readiness classifications."""

    NEEDS_CLARIFICATION = "needs_clarification"
    MISSING_INFORMATION = "missing_information"
    MISSING_DOCUMENTS = "missing_documents"
    PRESCRIBED_REQUIREMENT_UNMET = "prescribed_requirement_unmet"
    CONFLICTING_EVIDENCE = "conflicting_evidence"
    HUMAN_CLARIFICATION_REQUIRED = "human_clarification_required"
    READY_FOR_MOCK_PREPARATION = "ready_for_mock_preparation"


def contains_prohibited_certification_claim(text: str) -> bool:
    """Return True if output text falsely implies official approval or compliance certification."""
    return any(pattern.search(text) for pattern in PROHIBITED_CERTIFICATION_PATTERNS)


def assert_no_prohibited_claims(text: str) -> None:
    """Reject any generated narrative or rule label claiming official approval."""
    if contains_prohibited_certification_claim(text):
        raise DomainValidationError(
            "Prohibited official approval or compliance certification language detected.",
            code="prohibited_authority_claim",
        )


class ReadinessPackMetadata(BaseModel):
    """Server-enforced watermark and disclaimer metadata for generated packs."""

    pack_type: PackType
    version_no: int = Field(ge=1)
    is_synthetic: bool = True
    watermark_text: str = Field(default=SYNTHETIC_WATERMARK_TEXT, min_length=10)
    disclaimer: str = (
        "Readiness guidance prototype only. Does not submit to any government portal "
        "and does not constitute official approval or compliance certification."
    )


class ConfirmedFactSummary(BaseModel):
    """Compact verified fact summary embedded into a ReadinessDecisionPack."""

    fact_key: str
    value: object
    units: str | None = None
    currency: str | None = None
    verification_status: str
    version_no: int
    source_evidence_ref: str


class StructuredSourceCitation(BaseModel):
    """Exact relational link between a readiness pack and retrieved SourceVault clauses."""

    source_id: str
    clause_id: str | None = None
    source_code: str
    source_version: str
    clause_ref: str


class ReadinessPdfArtifactMeta(BaseModel):
    """Private Storage metadata and SHA-256 provenance for a rendered PDF pack."""

    storage_bucket: str = "readiness-artifacts"
    storage_object_path: str
    filename: str
    mime_type: str = "application/pdf"
    sha256_hash: str = Field(pattern="^[a-f0-9]{64}$")
    size_bytes: int = Field(gt=0)
    generated_at: datetime
    case_revision: int = Field(ge=0)
    language_code: str = "en-IN"


def _canonical_uuid_segment(value: str) -> str:
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"regready:{value}"))


def build_readiness_pdf_object_path(
    *,
    owner_user_id: str,
    case_id: str,
    pack_id: str,
    filename: str,
) -> str:
    """Construct canonical private bucket object key for readiness PDF artifacts."""
    owner_seg = _canonical_uuid_segment(owner_user_id)
    case_seg = _canonical_uuid_segment(case_id)
    pack_seg = _canonical_uuid_segment(pack_id)
    clean_name = re.sub(r"[^A-Za-z0-9._-]+", "_", filename.strip() or "readiness-pack.pdf")
    if not clean_name.lower().endswith(".pdf"):
        clean_name = f"{clean_name}.pdf"
    return f"{owner_seg}/{case_seg}/{pack_seg}/{clean_name}"


class StructuredDecisionPack(BaseModel):
    """Complete deterministic Readiness Decision Pack (Phase 2/5 structured JSON output)."""

    pack_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    case_id: str
    case_revision: int
    version_no: int = Field(ge=1)
    pack_type: PackType
    status: str = Field(default="current", pattern="^(current|invalidated)$")
    readiness_outcome: ReadinessOutcome
    business_name: str | None = None
    journey_id: str = "SYNTHETIC-MSME-REG-2026"
    journey_version: str = "1.0.0-synthetic"
    ruleset_id: str | None = None
    ruleset_version: str | None = None
    pack_version_label: str = "v1-readiness"
    is_complete_mock_package: bool = False
    evaluated_pathway: str | None = None
    confirmed_facts: list[ConfirmedFactSummary] = Field(default_factory=list)
    requirement_ledger: list[LedgerRequirementState] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    missing_evidence: list[str] = Field(default_factory=list)
    unmet_requirements: list[str] = Field(default_factory=list)
    conditional_or_unmet_reasons: list[str] = Field(default_factory=list)
    document_contradiction_summary: list[str] = Field(default_factory=list)
    delta_summary: str | None = None
    escalation_reasons: list[str] = Field(default_factory=list)
    permissible_next_actions: list[str] = Field(default_factory=list)
    conflicting_items: list[str] = Field(default_factory=list)
    source_references: list[str] = Field(default_factory=list)
    cited_sources: list[StructuredSourceCitation] = Field(default_factory=list)
    recommended_next_action: str
    audit_references: list[str] = Field(default_factory=list)
    is_synthetic: bool = True
    synthetic_watermark: str = SYNTHETIC_WATERMARK_TEXT
    disclaimer: str = (
        "Development-only synthetic readiness guidance. Never submits to government portals "
        "and never grants official approval, eligibility guarantee, or compliance certification."
    )
    artifact: ReadinessPdfArtifactMeta | None = None
    invalidated_reason: str | None = None
    invalidated_at: datetime | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ReadinessDecisionEngine:
    """Deterministically classifies readiness outcome and builds structured decision packs."""

    @staticmethod
    def determine_outcome(
        *,
        facts: dict[str, BusinessFactRecord],
        ledger_items: list[LedgerRequirementState],
        question_plan: QuestionPlanResult,
        evidence_graph: EvidenceGraphSnapshot,
        evaluated_pathway: str | None,
    ) -> tuple[ReadinessOutcome, str]:
        """Determine exact readiness status and safe next-step recommendation."""
        has_open_fact_conflicts = any(
            rec.verification_status == FactVerificationStatus.CONFLICTING
            or rec.has_open_contradictions()
            for rec in facts.values()
        )
        has_conflicting_ledger = any(
            item.fulfilment_status == RequirementFulfilment.CONFLICTING for item in ledger_items
        )
        if has_open_fact_conflicts or has_conflicting_ledger:
            return (
                ReadinessOutcome.CONFLICTING_EVIDENCE,
                "Resolve conflicting business facts or documentary evidence before proceeding.",
            )

        if question_plan.escalation_required:
            return (
                ReadinessOutcome.HUMAN_CLARIFICATION_REQUIRED,
                "Escalate ambiguous regulatory interpretation to human reviewer "
                "via AuthorityBridge.",
            )

        unmet = [
            item.requirement_code
            for item in ledger_items
            if item.fulfilment_status == RequirementFulfilment.UNMET
        ]
        if unmet:
            return (
                ReadinessOutcome.PRESCRIBED_REQUIREMENT_UNMET,
                f"Prescribed prerequisite requirement(s) unmet: {', '.join(unmet)}. "
                "Review eligibility constraints.",
            )

        has_unconfirmed_candidate = any(
            (ver := rec.current_version()) is not None
            and ver.verification_status
            in {
                FactVerificationStatus.EXTRACTED,
                FactVerificationStatus.EXTRACTED_CANDIDATE,
            }
            for rec in facts.values()
        )
        has_unresolved_or_conditional = any(
            item.applicability
            in {RequirementApplicability.UNRESOLVED, RequirementApplicability.CONDITIONAL}
            or (
                item.applicability == RequirementApplicability.APPLICABLE
                and item.fulfilment_status == RequirementFulfilment.NOT_ASSESSED
            )
            for item in ledger_items
        )
        if question_plan.pending_questions or has_unresolved_or_conditional:
            if has_unconfirmed_candidate:
                return (
                    ReadinessOutcome.NEEDS_CLARIFICATION,
                    "Confirm candidate values or answer pending clarification questions.",
                )
            return (
                ReadinessOutcome.MISSING_INFORMATION,
                "Answer pending mandatory business context questions to resolve pathway.",
            )

        missing_docs = [
            item.requirement_code
            for item in ledger_items
            if item.mandatory
            and item.applicability == RequirementApplicability.APPLICABLE
            and item.fulfilment_status == RequirementFulfilment.MISSING
        ]
        if missing_docs:
            return (
                ReadinessOutcome.MISSING_DOCUMENTS,
                f"Provide verified supporting documents for: {', '.join(missing_docs)}.",
            )

        # Verify every applicable mandatory requirement is satisfied & proven in EvidenceGraph
        applicable_items = [
            item
            for item in ledger_items
            if item.applicability == RequirementApplicability.APPLICABLE and item.mandatory
        ]
        all_satisfied = bool(applicable_items) and all(
            item.fulfilment_status == RequirementFulfilment.SATISFIED for item in applicable_items
        )
        explanations_by_code = {e.requirement_code: e for e in evidence_graph.explanations}
        all_supported = all(
            explanations_by_code.get(item.requirement_code) is not None
            and explanations_by_code[item.requirement_code].is_fully_supported
            for item in applicable_items
        )

        if all_satisfied and all_supported and evaluated_pathway is not None:
            return (
                ReadinessOutcome.READY_FOR_MOCK_PREPARATION,
                "All synthetic pathway checks and supporting document references are in place "
                "for watermarked mock preparation (non-official prototype only).",
            )

        return (
            ReadinessOutcome.NEEDS_CLARIFICATION,
            "Complete remaining verification checks before preparing mock submission.",
        )

    @classmethod
    def build_decision_pack(
        cls,
        *,
        case_id: str,
        case_revision: int,
        version_no: int,
        facts: dict[str, BusinessFactRecord],
        ledger_items: list[LedgerRequirementState],
        question_plan: QuestionPlanResult,
        evidence_graph: EvidenceGraphSnapshot,
        evaluated_pathway: str | None,
        audit_references: list[str],
        is_synthetic: bool = True,
        watermark_text: str = SYNTHETIC_WATERMARK_TEXT,
        business_name: str | None = None,
        journey_id: str = "SYNTHETIC-MSME-REG-2026",
        journey_version: str = "1.0.0-synthetic",
        ruleset_id: str | None = None,
        ruleset_version: str | None = None,
        document_contradiction_summary: list[str] | None = None,
        delta_summary: str | None = None,
        escalation_reasons: list[str] | None = None,
        active_escalation_statuses: list[str] | None = None,
    ) -> StructuredDecisionPack:
        """Build a fully traceable, watermarked StructuredDecisionPack."""
        outcome, next_action = cls.determine_outcome(
            facts=facts,
            ledger_items=ledger_items,
            question_plan=question_plan,
            evidence_graph=evidence_graph,
            evaluated_pathway=evaluated_pathway,
        )

        pack_type = (
            PackType.ESCALATION_DOSSIER
            if outcome == ReadinessOutcome.HUMAN_CLARIFICATION_REQUIRED
            else (
                PackType.MOCK_APPLICATION
                if outcome == ReadinessOutcome.READY_FOR_MOCK_PREPARATION
                else PackType.READINESS_REPORT
            )
        )

        confirmed_facts: list[ConfirmedFactSummary] = []
        conflicting_items: list[str] = []
        for fk in sorted(facts.keys()):
            rec = facts[fk]
            if (
                rec.verification_status == FactVerificationStatus.CONFLICTING
                or rec.has_open_contradictions()
            ):
                conflicting_items.append(fk)
            ver = rec.current_version()
            if ver and ver.verification_status in {
                FactVerificationStatus.USER_CONFIRMED,
                FactVerificationStatus.EVIDENCE_SUPPORTED,
                FactVerificationStatus.DOCUMENT_SUPPORTED,
            }:
                confirmed_facts.append(
                    ConfirmedFactSummary(
                        fact_key=fk,
                        value=ver.normalized_value,
                        units=ver.units,
                        currency=ver.currency,
                        verification_status=ver.verification_status.value,
                        version_no=ver.version_no,
                        source_evidence_ref=ver.source_evidence_ref,
                    )
                )

        missing_information = [
            q.fact_key for q in question_plan.pending_questions if q.fact_key is not None
        ]
        missing_evidence = sorted(
            {
                f"{item.requirement_code}:{ev}"
                for item in ledger_items
                if item.applicability == RequirementApplicability.APPLICABLE
                for ev in item.missing_evidence_types
            }
        )
        unmet_requirements = [
            item.requirement_code
            for item in ledger_items
            if item.fulfilment_status == RequirementFulfilment.UNMET
        ]
        conditional_or_unmet_reasons = [
            f"{item.requirement_code} ({item.applicability.value}/{item.fulfilment_status.value}): "
            f"{item.rationale}"
            for item in ledger_items
            if item.applicability
            in {RequirementApplicability.CONDITIONAL, RequirementApplicability.UNRESOLVED}
            or item.fulfilment_status
            in {RequirementFulfilment.UNMET, RequirementFulfilment.CONFLICTING}
        ]
        permissible_actions = [next_action]
        if missing_information:
            permissible_actions.append(
                f"Provide & confirm missing facts via Voice or Business Facts: "
                f"{', '.join(missing_information)}."
            )
        if missing_evidence:
            permissible_actions.append(
                f"Upload and verify supporting documents in Document Intake: "
                f"{', '.join(missing_evidence)}."
            )
        if document_contradiction_summary or conflicting_items:
            permissible_actions.append(
                "Resolve document-vs-speech contradictions via DocIntel resolution before mock "
                "preparation."
            )
        if active_escalation_statuses is not None:
            active_set = {s.strip().lower() for s in active_escalation_statuses if s}
            if "returned_to_user" in active_set:
                permissible_actions.append(
                    "Respond to the reviewer's clarification questions in the Escalation page."
                )
            if "in_review" in active_set:
                permissible_actions.append(
                    "Await completion of active human review in Escalation / Reviewer Workspace."
                )
            if "open" in active_set:
                permissible_actions.append(
                    "Await authorized human reviewer assignment in Escalation / Reviewer Workspace."
                )
        elif escalation_reasons and pack_type == PackType.ESCALATION_DOSSIER:
            permissible_actions.append(
                "Await authorized human reviewer clarification in Escalation / Reviewer Workspace."
            )

        # Deduplicate while preserving deterministic order
        permissible_actions = list(dict.fromkeys(permissible_actions))

        source_references = sorted(
            {
                f"{item.source_reference} ({item.clause_reference})"
                for item in ledger_items
                if item.source_reference and item.clause_reference
            }
        )

        assert_no_prohibited_claims(next_action)
        is_complete_mock = pack_type == PackType.MOCK_APPLICATION

        return StructuredDecisionPack(
            case_id=case_id,
            case_revision=case_revision,
            version_no=version_no,
            pack_type=pack_type,
            status="current",
            readiness_outcome=outcome,
            business_name=business_name,
            journey_id=journey_id,
            journey_version=journey_version,
            ruleset_id=ruleset_id,
            ruleset_version=ruleset_version,
            pack_version_label=f"v{version_no}-{pack_type.value}",
            is_complete_mock_package=is_complete_mock,
            evaluated_pathway=evaluated_pathway,
            confirmed_facts=confirmed_facts,
            requirement_ledger=ledger_items,
            missing_information=missing_information,
            missing_evidence=missing_evidence,
            unmet_requirements=unmet_requirements,
            conditional_or_unmet_reasons=conditional_or_unmet_reasons,
            document_contradiction_summary=list(document_contradiction_summary or []),
            delta_summary=delta_summary,
            escalation_reasons=list(escalation_reasons or []),
            permissible_next_actions=permissible_actions,
            conflicting_items=sorted(set(conflicting_items)),
            source_references=source_references,
            recommended_next_action=next_action,
            audit_references=audit_references,
            is_synthetic=is_synthetic,
            synthetic_watermark=watermark_text,
        )
