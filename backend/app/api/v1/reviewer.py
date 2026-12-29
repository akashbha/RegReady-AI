"""Version 1 API endpoints for Phase 6 AuthorityBridge & Human-in-the-Loop Review."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import Settings, get_settings
from app.core.security import AuthPrincipal, UserRole, get_current_principal, require_roles
from app.modules.authority_bridge import (
    EscalationDossierPacket,
    EscalationResolutionOutcome,
    EscalationSummary,
    EscalationTriggerReason,
)
from app.modules.business_context import BusinessFactRecord
from app.modules.doc_intel import DocumentExtractionRecord
from app.modules.evidence_graph import EvidenceGraphSnapshot
from app.modules.path_delta import EvaluationSnapshot, EvidenceSubmissionRecord, PathDeltaSummary
from app.modules.readiness_pack import StructuredDecisionPack
from app.repositories import (
    AuditEventRecord,
    BusinessCaseAggregate,
    ReviewerQueueItem,
    get_case_repository,
)
from app.repositories.knowledge_repo import KnowledgeRepository, get_knowledge_repository
from app.services import DeterministicCaseService

router = APIRouter(tags=["authority-bridge"])

PrincipalDep = Annotated[AuthPrincipal, Depends(get_current_principal)]
ReviewerOrAdminDep = Annotated[
    AuthPrincipal, Depends(require_roles(UserRole.REVIEWER, UserRole.ADMIN))
]
AdminDep = Annotated[AuthPrincipal, Depends(require_roles(UserRole.ADMIN))]
SettingsDep = Annotated[Settings, Depends(get_settings)]


def _get_case_service(
    settings: Annotated[Settings, Depends(get_settings)],
) -> DeterministicCaseService:
    repo = get_case_repository(settings)
    return DeterministicCaseService(repo=repo, settings=settings)


def _get_knowledge_repo(
    settings: Annotated[Settings, Depends(get_settings)],
) -> KnowledgeRepository:
    return get_knowledge_repository(settings)


CaseServiceDep = Annotated[DeterministicCaseService, Depends(_get_case_service)]
KnowledgeRepoDep = Annotated[KnowledgeRepository, Depends(_get_knowledge_repo)]


class ReviewerQueueResponse(BaseModel):
    actor_user_id: str
    actor_role: str
    items: list[ReviewerQueueItem] = Field(default_factory=list)
    total_count: int = 0
    note: str = (
        "SYNTHETIC-MSME-REG-2026: Simulated expert escalation review queue. "
        "Reviewers cannot issue official government approval."
    )


class SanitizedReviewerDocumentMeta(BaseModel):
    document_id: str
    document_type: str
    original_filename: str
    mime_type: str
    file_size_bytes: int
    sha256_hash: str
    intake_status: str
    rejection_reason: str | None = None
    page_count: int | None = None
    is_scanned: bool = False
    created_at: datetime


class ReviewerCaseWorkspaceResponse(BaseModel):
    actor_user_id: str
    actor_role: str
    case_id: str
    case_code: str
    business_name: str
    journey_id: str
    journey_version: str
    is_synthetic: bool
    preferred_language: str
    case_revision: int
    status: str
    evaluated_pathway: str | None = None
    facts: dict[str, BusinessFactRecord] = Field(default_factory=dict)
    evidence_items: list[EvidenceSubmissionRecord] = Field(default_factory=list)
    documents: list[SanitizedReviewerDocumentMeta] = Field(default_factory=list)
    document_extractions: list[DocumentExtractionRecord] = Field(default_factory=list)
    latest_evaluation: EvaluationSnapshot | None = None
    delta_history: list[PathDeltaSummary] = Field(default_factory=list)
    latest_evidence_graph: EvidenceGraphSnapshot | None = None
    packs: list[StructuredDecisionPack] = Field(default_factory=list)
    escalations: list[EscalationSummary] = Field(default_factory=list)
    dossiers: list[EscalationDossierPacket] = Field(default_factory=list)
    audit_logs: list[AuditEventRecord] = Field(default_factory=list)
    updated_at: datetime


class EscalationActionResponse(BaseModel):
    case: BusinessCaseAggregate
    escalation: EscalationSummary


class RequestEscalationBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(ge=0)
    trigger_reason: EscalationTriggerReason = EscalationTriggerReason.USER_REQUESTED
    summary: str = Field(min_length=3, max_length=1500)
    unresolved_items: list[str] = Field(default_factory=list)
    idempotency_key: str | None = Field(default=None, max_length=128)


class StartReviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(ge=0)
    reviewer_notes: str | None = Field(default=None, max_length=2000)
    idempotency_key: str | None = Field(default=None, max_length=128)


class RequestClarificationBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(ge=0)
    requested_questions: list[str] = Field(min_length=1, max_length=10)
    reviewer_notes: str = Field(min_length=3, max_length=2000)
    idempotency_key: str | None = Field(default=None, max_length=128)


class ApplicantResponseBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(ge=0)
    clarification_response: str = Field(min_length=2, max_length=4000)
    idempotency_key: str | None = Field(default=None, max_length=128)


class EvidenceDispositionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(ge=0)
    extraction_id: str = Field(min_length=3, max_length=128)
    disposition: str = Field(pattern="^(accepted|disputed|dismissed|pending_review)$")
    notes: str = Field(min_length=3, max_length=2000)
    idempotency_key: str | None = Field(default=None, max_length=128)


class ResolveEscalationBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(ge=0)
    outcome: EscalationResolutionOutcome
    reviewer_notes: str = Field(min_length=3, max_length=3000)
    cited_source_ids: list[str] = Field(default_factory=list)
    cited_clause_refs: list[str] = Field(default_factory=list)
    recommended_next_steps: list[str] = Field(default_factory=list)
    idempotency_key: str | None = Field(default=None, max_length=128)


class ReopenEscalationBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_revision: int = Field(ge=0)
    reason: str = Field(min_length=3, max_length=1500)
    idempotency_key: str | None = Field(default=None, max_length=128)


@router.get("/reviewer/queue", response_model=ReviewerQueueResponse)
async def reviewer_escalation_queue(
    principal: ReviewerOrAdminDep,
    service: CaseServiceDep,
    status_filter: str | None = Query(default=None, alias="status"),
    trigger_reason: str | None = Query(default=None),
    search: str | None = Query(default=None),
) -> ReviewerQueueResponse:
    """Role-restricted reviewer escalation queue (assigned-only for reviewers, all for admins)."""
    items = service.list_reviewer_queue(
        principal=principal,
        status=status_filter,
        trigger_reason=trigger_reason,
        search=search,
    )
    return ReviewerQueueResponse(
        actor_user_id=principal.user_id,
        actor_role=principal.role.value,
        items=items,
        total_count=len(items),
    )


@router.get("/reviewer/cases/{case_id}", response_model=ReviewerCaseWorkspaceResponse)
async def get_reviewer_case_workspace(
    case_id: str,
    principal: ReviewerOrAdminDep,
    service: CaseServiceDep,
) -> ReviewerCaseWorkspaceResponse:
    """Return sanitized case + escalation dossier for assigned reviewer or admin."""
    agg, dossiers = service.get_reviewer_case_detail(
        case_id=case_id,
        principal=principal,
    )
    sanitized_docs = [
        SanitizedReviewerDocumentMeta(
            document_id=d.document_id,
            document_type=d.document_type,
            original_filename=d.original_filename,
            mime_type=d.mime_type,
            file_size_bytes=d.file_size_bytes,
            sha256_hash=d.sha256_hash,
            intake_status=d.intake_status,
            rejection_reason=d.rejection_reason,
            page_count=d.page_count,
            is_scanned=d.is_scanned,
            created_at=d.created_at,
        )
        for d in agg.documents
    ]
    # Redact multi-page raw extracted_text in workspace overview to avoid excessive disclosure
    sanitized_extractions = [
        ext.model_copy(update={"extracted_text": None}) for ext in agg.document_extractions
    ]
    dossiers = [d.for_review(agg.case_id, agg.case_revision, agg.facts) for d in dossiers]
    by_request = {d.escalation_id: d for d in dossiers}
    return ReviewerCaseWorkspaceResponse(
        actor_user_id=principal.user_id,
        actor_role=principal.role.value,
        case_id=agg.case_id,
        case_code=agg.case_code,
        business_name=agg.business_name,
        journey_id=agg.journey_id,
        journey_version=agg.journey_version,
        is_synthetic=agg.is_synthetic,
        preferred_language=agg.preferred_language,
        case_revision=agg.case_revision,
        status=agg.status,
        evaluated_pathway=agg.evaluated_pathway,
        facts=agg.facts,
        evidence_items=agg.evidence_items,
        documents=sanitized_docs,
        document_extractions=sanitized_extractions,
        latest_evaluation=agg.latest_evaluation,
        delta_history=agg.delta_history,
        latest_evidence_graph=agg.latest_evidence_graph,
        packs=agg.packs,
        escalations=[
            esc.model_copy(update={"dossier": by_request.get(esc.escalation_id, esc.dossier)})
            for esc in agg.escalations
        ],
        dossiers=dossiers,
        audit_logs=agg.audit_logs,
        updated_at=agg.updated_at,
    )


@router.post("/cases/{case_id}/escalations/request", response_model=EscalationActionResponse)
async def request_case_escalation(
    case_id: str,
    payload: RequestEscalationBody,
    principal: PrincipalDep,
    service: CaseServiceDep,
) -> EscalationActionResponse:
    """Allow an applicant owner or admin to escalate an unresolved condition for human review."""
    saved, esc = service.request_escalation(
        case_id=case_id,
        principal=principal,
        expected_revision=payload.expected_revision,
        trigger_reason=payload.trigger_reason,
        summary=payload.summary,
        unresolved_items=payload.unresolved_items,
        idempotency_key=payload.idempotency_key,
    )
    return EscalationActionResponse(case=saved, escalation=esc)


@router.post(
    "/cases/{case_id}/escalations/{escalation_id}/start-review",
    response_model=EscalationActionResponse,
)
async def start_case_escalation_review(
    case_id: str,
    escalation_id: str,
    payload: StartReviewBody,
    principal: ReviewerOrAdminDep,
    service: CaseServiceDep,
) -> EscalationActionResponse:
    """Assigned reviewer or admin begins active review of an escalation."""
    saved, esc = service.start_escalation_review(
        case_id=case_id,
        escalation_id=escalation_id,
        principal=principal,
        expected_revision=payload.expected_revision,
        reviewer_notes=payload.reviewer_notes,
        idempotency_key=payload.idempotency_key,
    )
    return EscalationActionResponse(case=saved, escalation=esc)


@router.post(
    "/cases/{case_id}/escalations/{escalation_id}/request-clarification",
    response_model=EscalationActionResponse,
)
async def request_escalation_clarification(
    case_id: str,
    escalation_id: str,
    payload: RequestClarificationBody,
    principal: ReviewerOrAdminDep,
    service: CaseServiceDep,
) -> EscalationActionResponse:
    """Return escalation to applicant with explicit clarification or missing document requests."""
    saved, esc = service.request_escalation_clarification(
        case_id=case_id,
        escalation_id=escalation_id,
        principal=principal,
        expected_revision=payload.expected_revision,
        requested_questions=payload.requested_questions,
        reviewer_notes=payload.reviewer_notes,
        idempotency_key=payload.idempotency_key,
    )
    return EscalationActionResponse(case=saved, escalation=esc)


@router.post(
    "/cases/{case_id}/escalations/{escalation_id}/respond",
    response_model=EscalationActionResponse,
)
async def respond_to_case_escalation(
    case_id: str,
    escalation_id: str,
    payload: ApplicantResponseBody,
    principal: PrincipalDep,
    service: CaseServiceDep,
) -> EscalationActionResponse:
    """Submit applicant clarification response when status is returned_to_user."""
    saved, esc = service.respond_to_escalation(
        case_id=case_id,
        escalation_id=escalation_id,
        principal=principal,
        expected_revision=payload.expected_revision,
        clarification_response=payload.clarification_response,
        idempotency_key=payload.idempotency_key,
    )
    return EscalationActionResponse(case=saved, escalation=esc)


@router.post(
    "/cases/{case_id}/escalations/{escalation_id}/evidence-review",
    response_model=BusinessCaseAggregate,
)
async def record_escalation_evidence_disposition(
    case_id: str,
    escalation_id: str,
    payload: EvidenceDispositionBody,
    principal: ReviewerOrAdminDep,
    service: CaseServiceDep,
) -> BusinessCaseAggregate:
    """Record assigned reviewer disposition on document extraction evidence."""
    return service.review_document_extraction_evidence(
        case_id=case_id,
        extraction_id=payload.extraction_id,
        principal=principal,
        expected_revision=payload.expected_revision,
        disposition=payload.disposition,
        notes=payload.notes,
        escalation_id=escalation_id,
        idempotency_key=payload.idempotency_key,
    )


@router.post(
    "/cases/{case_id}/escalations/{escalation_id}/resolve",
    response_model=EscalationActionResponse,
)
async def resolve_case_escalation(
    case_id: str,
    escalation_id: str,
    payload: ResolveEscalationBody,
    principal: ReviewerOrAdminDep,
    service: CaseServiceDep,
    knowledge_repo: KnowledgeRepoDep,
) -> EscalationActionResponse:
    """Resolve escalation with source-grounded notes & trigger deterministic re-evaluation."""
    saved, esc = service.resolve_escalation(
        case_id=case_id,
        escalation_id=escalation_id,
        principal=principal,
        expected_revision=payload.expected_revision,
        outcome=payload.outcome,
        reviewer_notes=payload.reviewer_notes,
        cited_source_ids=payload.cited_source_ids,
        cited_clause_refs=payload.cited_clause_refs,
        recommended_next_steps=payload.recommended_next_steps,
        knowledge_repo=knowledge_repo,
        idempotency_key=payload.idempotency_key,
    )
    return EscalationActionResponse(case=saved, escalation=esc)


@router.post(
    "/cases/{case_id}/escalations/{escalation_id}/reopen",
    response_model=EscalationActionResponse,
)
async def reopen_case_escalation(
    case_id: str,
    escalation_id: str,
    payload: ReopenEscalationBody,
    principal: AdminDep,
    service: CaseServiceDep,
) -> EscalationActionResponse:
    """Admin-only explicit reopen of a previously resolved escalation."""
    saved, esc = service.reopen_escalation(
        case_id=case_id,
        escalation_id=escalation_id,
        principal=principal,
        expected_revision=payload.expected_revision,
        reason=payload.reason,
        idempotency_key=payload.idempotency_key,
    )
    return EscalationActionResponse(case=saved, escalation=esc)
