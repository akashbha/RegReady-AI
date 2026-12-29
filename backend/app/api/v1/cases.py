"""Version 1 API endpoints for Phase 2 deterministic case management & evaluation."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, Response, UploadFile, status
from pydantic import BaseModel, Field

from app.adapters.providers import get_storage_adapter
from app.adapters.storage import PrivateDocumentStorage, SignedDownloadUrl
from app.core.config import Settings, get_settings
from app.core.exceptions import EnvironmentIsolationError
from app.core.security import AuthPrincipal, UserRole, get_current_principal, require_roles
from app.modules.business_context import (
    BusinessFactRecord,
    ConfirmationStatus,
    FactUpdateInput,
    FactVerificationStatus,
)
from app.modules.evidence_graph import EvidenceGraphSnapshot
from app.modules.minimum_question import QuestionPlanResult
from app.modules.path_delta import EvidenceSubmissionRecord, PathDeltaSummary
from app.modules.readiness_pack import ReadinessPdfArtifactMeta, StructuredDecisionPack
from app.modules.regulatory_ledger import LedgerRequirementState
from app.modules.synthetic_journey import (
    SYNTHETIC_DEMO_SCENARIOS,
    SYNTHETIC_SOURCE_CLAUSES,
    build_synthetic_rule_manifest,
)
from app.repositories import (
    AuditEventRecord,
    BusinessCaseAggregate,
    CaseDocumentRecord,
    get_case_repository,
)
from app.services import DeterministicCaseService

router = APIRouter(tags=["cases"])


def _get_case_service(
    settings: Annotated[Settings, Depends(get_settings)],
) -> DeterministicCaseService:
    repo = get_case_repository(settings)
    return DeterministicCaseService(repo=repo, settings=settings)


CaseServiceDep = Annotated[DeterministicCaseService, Depends(_get_case_service)]
PrincipalDep = Annotated[AuthPrincipal, Depends(get_current_principal)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
StorageDep = Annotated[PrivateDocumentStorage, Depends(get_storage_adapter)]


class CreateCaseRequest(BaseModel):
    business_name: str = Field(min_length=2, max_length=200)
    preferred_language: str = Field(default="en-IN", min_length=2, max_length=20)


class CaseSummaryResponse(BaseModel):
    case_id: str
    case_code: str
    business_name: str
    journey_id: str
    journey_version: str
    is_synthetic: bool
    preferred_language: str
    case_revision: int
    status: str
    evaluated_pathway: str | None
    readiness_outcome: str | None


class UpdateFactRequest(BaseModel):
    expected_revision: int = Field(ge=0)
    fact_key: str = Field(pattern="^[a-z0-9_]+$")
    value: Any = None
    is_explicit_null: bool = False
    source_evidence_ref: str = Field(default="turn:manual-ui-entry", min_length=1)
    source_type: str = Field(
        default="user_text",
        pattern="^(user_voice|user_text|user_edit|document|system|synthetic_fixture)$",
    )
    confirmation_status: ConfirmationStatus = ConfirmationStatus.CONFIRMED
    verification_status: FactVerificationStatus = FactVerificationStatus.USER_CONFIRMED
    correction_reason: str | None = None
    idempotency_key: str | None = None
    record_as_conflict_if_different: bool = False


class RegisterEvidenceRequest(BaseModel):
    expected_revision: int = Field(ge=0)
    evidence_type: str = Field(min_length=2, max_length=100)
    title: str = Field(min_length=2, max_length=200)
    status: str = Field(default="verified", pattern="^(verified|conflicting|rejected)$")
    idempotency_key: str | None = None


class EvaluateCaseRequest(BaseModel):
    expected_revision: int = Field(ge=0)
    idempotency_key: str | None = None


class PathwayResponse(BaseModel):
    case_id: str
    case_revision: int
    journey_id: str
    journey_version: str
    is_synthetic: bool
    evaluated_pathway: str | None
    status: str
    rule_results: dict[str, Any]
    source_clauses: dict[str, str]


class SyntheticScenarioBrief(BaseModel):
    scenario_id: str
    title: str
    category: str
    business_name: str
    description: str
    expected_outcome: str
    expected_pathway: str | None


class InstantiateScenarioRequest(BaseModel):
    apply_follow_up: bool = True


def _to_summary(agg: BusinessCaseAggregate) -> CaseSummaryResponse:
    latest_pack = agg.packs[-1] if agg.packs else None
    return CaseSummaryResponse(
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
        readiness_outcome=latest_pack.readiness_outcome.value if latest_pack else None,
    )


@router.post("/cases", response_model=BusinessCaseAggregate, status_code=status.HTTP_201_CREATED)
async def create_case(
    payload: CreateCaseRequest,
    principal: PrincipalDep,
    service: CaseServiceDep,
) -> BusinessCaseAggregate:
    """Create a new fictional/synthetic MSME business case."""
    return service.create_case(
        principal=principal,
        business_name=payload.business_name,
        preferred_language=payload.preferred_language,
    )


@router.get("/cases", response_model=list[CaseSummaryResponse])
async def list_cases(
    principal: PrincipalDep,
    service: CaseServiceDep,
) -> list[CaseSummaryResponse]:
    """List cases accessible to the authenticated caller."""
    return [_to_summary(c) for c in service.list_cases(principal=principal)]


@router.get("/cases/{case_id}", response_model=BusinessCaseAggregate)
async def get_case(
    case_id: str,
    principal: PrincipalDep,
    service: CaseServiceDep,
) -> BusinessCaseAggregate:
    """Retrieve complete case aggregate including facts, ledger, deltas, packs, and audit logs."""
    return service.get_case(case_id=case_id, principal=principal)


@router.get("/cases/{case_id}/facts", response_model=dict[str, BusinessFactRecord])
async def get_case_facts(
    case_id: str,
    principal: PrincipalDep,
    service: CaseServiceDep,
) -> dict[str, BusinessFactRecord]:
    """Retrieve structured versioned facts and contradictions for a case."""
    return service.get_case(case_id=case_id, principal=principal).facts


@router.post("/cases/{case_id}/facts", response_model=BusinessCaseAggregate)
async def upsert_case_fact(
    case_id: str,
    payload: UpdateFactRequest,
    principal: PrincipalDep,
    service: CaseServiceDep,
) -> BusinessCaseAggregate:
    """Confirm, correct, or record a conflicting business fact with optimistic concurrency."""
    update = FactUpdateInput(
        fact_key=payload.fact_key,
        value=payload.value,
        is_explicit_null=payload.is_explicit_null,
        source_evidence_ref=payload.source_evidence_ref,
        source_type=payload.source_type,
        confirmation_status=payload.confirmation_status,
        verification_status=payload.verification_status,
        correction_reason=payload.correction_reason,
        idempotency_key=payload.idempotency_key,
    )
    return service.update_fact(
        case_id=case_id,
        principal=principal,
        expected_revision=payload.expected_revision,
        update=update,
        record_as_conflict_if_different=payload.record_as_conflict_if_different,
    )


@router.post("/cases/{case_id}/documents", response_model=BusinessCaseAggregate)
async def register_case_document_evidence(
    case_id: str,
    payload: RegisterEvidenceRequest,
    principal: PrincipalDep,
    service: CaseServiceDep,
) -> BusinessCaseAggregate:
    """Register synthetic/test supporting evidence metadata and recompute affected ledger items."""
    return service.register_evidence(
        case_id=case_id,
        principal=principal,
        expected_revision=payload.expected_revision,
        evidence_type=payload.evidence_type,
        title=payload.title,
        status=payload.status,
        idempotency_key=payload.idempotency_key,
    )


@router.get("/cases/{case_id}/documents", response_model=list[EvidenceSubmissionRecord])
async def list_case_evidence(
    case_id: str,
    principal: PrincipalDep,
    service: CaseServiceDep,
) -> list[EvidenceSubmissionRecord]:
    """List registered supporting evidence items for a case."""
    return service.get_case(case_id=case_id, principal=principal).evidence_items


@router.post("/cases/{case_id}/evaluate", response_model=BusinessCaseAggregate)
async def evaluate_case(
    case_id: str,
    payload: EvaluateCaseRequest,
    principal: PrincipalDep,
    service: CaseServiceDep,
) -> BusinessCaseAggregate:
    """Execute full deterministic evaluation pass with optimistic revision guard."""
    return service.evaluate_case(
        case_id=case_id,
        principal=principal,
        expected_revision=payload.expected_revision,
        idempotency_key=payload.idempotency_key,
    )


@router.get("/cases/{case_id}/next-question", response_model=QuestionPlanResult)
async def get_next_question(
    case_id: str,
    principal: PrincipalDep,
    service: CaseServiceDep,
) -> QuestionPlanResult:
    """Return prioritized Minimum Question Engine clarification plan."""
    agg = service.get_case(case_id=case_id, principal=principal)
    assert agg.latest_question_plan is not None
    return agg.latest_question_plan


@router.get("/cases/{case_id}/pathway", response_model=PathwayResponse)
async def get_pathway(
    case_id: str,
    principal: PrincipalDep,
    service: CaseServiceDep,
) -> PathwayResponse:
    """Return current deterministic regulatory pathway and rule evaluation snapshot."""
    agg = service.get_case(case_id=case_id, principal=principal)
    return PathwayResponse(
        case_id=agg.case_id,
        case_revision=agg.case_revision,
        journey_id=agg.journey_id,
        journey_version=agg.journey_version,
        is_synthetic=agg.is_synthetic,
        evaluated_pathway=agg.evaluated_pathway,
        status=agg.status,
        rule_results={
            k: v.model_dump()
            for k, v in (
                agg.latest_evaluation.rule_results.items() if agg.latest_evaluation else {}
            )
        },
        source_clauses=SYNTHETIC_SOURCE_CLAUSES,
    )


@router.get("/cases/{case_id}/ledger", response_model=list[LedgerRequirementState])
async def get_ledger(
    case_id: str,
    principal: PrincipalDep,
    service: CaseServiceDep,
) -> list[LedgerRequirementState]:
    """Return Regulatory State Ledger for a case."""
    agg = service.get_case(case_id=case_id, principal=principal)
    return agg.latest_evaluation.ledger_items if agg.latest_evaluation else []


@router.get("/cases/{case_id}/deltas", response_model=list[PathDeltaSummary])
async def get_deltas(
    case_id: str,
    principal: PrincipalDep,
    service: CaseServiceDep,
) -> list[PathDeltaSummary]:
    """Return chronological PathDelta diff history."""
    return service.get_case(case_id=case_id, principal=principal).delta_history


@router.get("/cases/{case_id}/evidence", response_model=EvidenceGraphSnapshot)
async def get_evidence_graph(
    case_id: str,
    principal: PrincipalDep,
    service: CaseServiceDep,
) -> EvidenceGraphSnapshot:
    """Return EvidenceGraph provenance nodes, edges, and requirement explanations."""
    agg = service.get_case(case_id=case_id, principal=principal)
    assert agg.latest_evidence_graph is not None
    return agg.latest_evidence_graph


@router.get("/cases/{case_id}/readiness", response_model=list[StructuredDecisionPack])
async def get_readiness_packs(
    case_id: str,
    principal: PrincipalDep,
    service: CaseServiceDep,
) -> list[StructuredDecisionPack]:
    """Return current and invalidated StructuredDecisionPack history."""
    return service.get_case(case_id=case_id, principal=principal).packs


@router.get("/cases/{case_id}/audit", response_model=list[AuditEventRecord])
async def get_audit_logs(
    case_id: str,
    principal: PrincipalDep,
    service: CaseServiceDep,
) -> list[AuditEventRecord]:
    """Return append-only audit log history for a case."""
    return service.get_case(case_id=case_id, principal=principal).audit_logs


class AssignReviewerRequest(BaseModel):
    assigned_reviewer_id: str | None = Field(default=None, min_length=36, max_length=36)
    escalation_id: str | None = Field(default=None, min_length=3, max_length=128)
    expected_revision: int | None = Field(default=None, ge=0)
    idempotency_key: str | None = Field(default=None, max_length=128)
    assignment_note: str | None = Field(default=None, max_length=1000)


class CaseDocumentUploadResponse(BaseModel):
    case: BusinessCaseAggregate
    document: CaseDocumentRecord


class SignedDownloadRequest(BaseModel):
    expires_in_seconds: int = Field(default=30, ge=5, le=60)


@router.post(
    "/cases/{case_id}/files/upload",
    response_model=CaseDocumentUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_case_private_document(
    case_id: str,
    expected_revision: Annotated[int, Form(ge=0)],
    document_type: Annotated[str, Form(min_length=2, max_length=100)],
    file: Annotated[UploadFile, File(...)],
    principal: PrincipalDep,
    service: CaseServiceDep,
    storage: StorageDep,
    idempotency_key: Annotated[str | None, Form()] = None,
) -> CaseDocumentUploadResponse:
    """Validate and upload a supporting document into private storage strictly for owner."""
    content = await file.read()
    updated_case, doc = service.upload_case_document(
        case_id=case_id,
        principal=principal,
        expected_revision=expected_revision,
        document_type=document_type,
        filename=file.filename or "upload.bin",
        mime_type=file.content_type or "application/octet-stream",
        content=content,
        storage=storage,
        idempotency_key=idempotency_key,
    )
    return CaseDocumentUploadResponse(case=updated_case, document=doc)


@router.get("/cases/{case_id}/files", response_model=list[CaseDocumentRecord])
async def list_case_private_documents(
    case_id: str,
    principal: PrincipalDep,
    service: CaseServiceDep,
) -> list[CaseDocumentRecord]:
    """List case-scoped private document metadata from DB without touching bucket listings."""
    return service.list_case_documents(case_id=case_id, principal=principal)


@router.get("/cases/{case_id}/files/{document_id}", response_model=CaseDocumentRecord)
async def get_case_private_document(
    case_id: str,
    document_id: str,
    principal: PrincipalDep,
    service: CaseServiceDep,
) -> CaseDocumentRecord:
    """Fetch single private document metadata enforcing strict case_id == doc.case_id."""
    return service.get_case_document(
        case_id=case_id,
        document_id=document_id,
        principal=principal,
    )


@router.post(
    "/cases/{case_id}/files/{document_id}/download-url",
    response_model=SignedDownloadUrl,
)
async def issue_case_document_download_url(
    case_id: str,
    document_id: str,
    payload: SignedDownloadRequest,
    principal: PrincipalDep,
    service: CaseServiceDep,
    storage: StorageDep,
) -> SignedDownloadUrl:
    """Issue a short-lived signed download URL strictly after ownership/assigned check."""
    return service.issue_document_signed_download_url(
        case_id=case_id,
        document_id=document_id,
        principal=principal,
        storage=storage,
        expires_in_seconds=payload.expires_in_seconds,
    )


@router.get("/cases/{case_id}/files/{document_id}/download")
async def proxy_download_case_document(
    case_id: str,
    document_id: str,
    principal: PrincipalDep,
    service: CaseServiceDep,
    storage: StorageDep,
) -> Response:
    """Authenticated backend download proxy enforcing live authorization at transfer time."""
    doc, data = service.download_case_document_bytes(
        case_id=case_id,
        document_id=document_id,
        principal=principal,
        storage=storage,
    )
    return Response(
        content=data.content,
        media_type=doc.mime_type,
        headers={
            "Content-Disposition": f'attachment; filename="{doc.original_filename}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


class GenerateReadinessPdfRequest(BaseModel):
    language_code: str | None = Field(
        default=None,
        pattern="^(en-IN|hi-IN|kn-IN)$",
    )


class GenerateReadinessPdfResponse(BaseModel):
    case: BusinessCaseAggregate
    pack: StructuredDecisionPack
    artifact: ReadinessPdfArtifactMeta


@router.post(
    "/cases/{case_id}/readiness/{pack_id}/pdf",
    response_model=GenerateReadinessPdfResponse,
)
async def generate_case_readiness_pdf(
    case_id: str,
    pack_id: str,
    principal: PrincipalDep,
    service: CaseServiceDep,
    storage: StorageDep,
    payload: GenerateReadinessPdfRequest | None = None,
) -> GenerateReadinessPdfResponse:
    """Generate/return deterministic watermarked readiness/mock/escalation PDF."""
    agg, pack, meta = service.generate_readiness_pdf(
        case_id=case_id,
        pack_id=pack_id,
        principal=principal,
        storage=storage,
        language_code=payload.language_code if payload else None,
    )
    return GenerateReadinessPdfResponse(case=agg, pack=pack, artifact=meta)


@router.get("/cases/{case_id}/readiness/{pack_id}/pdf/download")
async def download_case_readiness_pdf(
    case_id: str,
    pack_id: str,
    principal: PrincipalDep,
    service: CaseServiceDep,
    storage: StorageDep,
    historical: bool = False,
) -> Response:
    """Authorized download proxy; refuses invalidated packs unless historical=true."""
    pack, data, filename = service.download_readiness_pdf(
        case_id=case_id,
        pack_id=pack_id,
        principal=principal,
        storage=storage,
        allow_historical=historical,
    )
    return Response(
        content=data.content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-RegReady-Pack-Status": pack.status,
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


@router.post(
    "/cases/{case_id}/readiness/{pack_id}/pdf/download-url",
    response_model=SignedDownloadUrl,
)
async def issue_case_readiness_pdf_download_url(
    case_id: str,
    pack_id: str,
    payload: SignedDownloadRequest,
    principal: PrincipalDep,
    service: CaseServiceDep,
    storage: StorageDep,
) -> SignedDownloadUrl:
    """Issue a short-lived signed download URL strictly after ownership/assigned check."""
    return service.issue_readiness_pdf_signed_url(
        case_id=case_id,
        pack_id=pack_id,
        principal=principal,
        storage=storage,
        expires_in_seconds=payload.expires_in_seconds,
    )


@router.post("/cases/{case_id}/escalations/assign", response_model=BusinessCaseAggregate)
async def assign_case_escalation_reviewer(
    case_id: str,
    payload: AssignReviewerRequest,
    principal: Annotated[AuthPrincipal, Depends(require_roles(UserRole.ADMIN))],
    service: CaseServiceDep,
) -> BusinessCaseAggregate:
    """Admin-only reviewer assignment for an escalated synthetic case."""
    return service.assign_escalation_reviewer(
        case_id=case_id,
        principal=principal,
        assigned_reviewer_id=payload.assigned_reviewer_id,
        escalation_id=payload.escalation_id,
        expected_revision=payload.expected_revision,
        idempotency_key=payload.idempotency_key,
        assignment_note=payload.assignment_note,
    )


class OfficialSubmissionAttemptRequest(BaseModel):
    requested_action: str = Field(default="submit_official_application", max_length=120)


@router.post("/cases/{case_id}/submit", status_code=status.HTTP_403_FORBIDDEN)
async def attempt_official_submission(
    case_id: str,
    payload: OfficialSubmissionAttemptRequest,
    principal: PrincipalDep,
    service: CaseServiceDep,
) -> None:
    """Explicitly refuse live government submissions or official certifications."""
    service.refuse_official_submission(
        case_id=case_id,
        principal=principal,
        requested_action=payload.requested_action,
    )


@router.get("/synthetic/scenarios", response_model=list[SyntheticScenarioBrief])
async def list_synthetic_scenarios(
    principal: PrincipalDep,
    settings: SettingsDep,
) -> list[SyntheticScenarioBrief]:
    """List reproducible SYNTHETIC-MSME-REG-2026 scenarios (blocked in production)."""
    if not settings.can_use_synthetic_rules:
        raise EnvironmentIsolationError(
            "Synthetic scenarios are disabled in production or official journey mode."
        )
    _ = principal
    return [
        SyntheticScenarioBrief(
            scenario_id=s.scenario_id,
            title=s.title,
            category=s.category,
            business_name=s.business_name,
            description=s.description,
            expected_outcome=s.expected_outcome,
            expected_pathway=s.expected_pathway,
        )
        for s in SYNTHETIC_DEMO_SCENARIOS
    ]


@router.get("/synthetic/ruleset")
async def get_synthetic_ruleset_summary(
    principal: PrincipalDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    """Expose synthetic fact schemas, ruleset version, and source clauses (blocked in prod)."""
    if not settings.can_use_synthetic_rules:
        raise EnvironmentIsolationError(
            "Synthetic ruleset inspection is disabled in production or official journey mode."
        )
    _ = principal
    manifest = build_synthetic_rule_manifest()
    return {
        "ruleset_id": manifest.ruleset_id,
        "ruleset_version": manifest.ruleset_version,
        "journey_id": manifest.journey_id,
        "is_synthetic": manifest.is_synthetic,
        "watermark_text": manifest.watermark_text,
        "fact_schemas": {k: v.model_dump() for k, v in manifest.fact_schemas.items()},
        "rules_count": len(manifest.rules),
        "source_clauses": SYNTHETIC_SOURCE_CLAUSES,
    }


@router.post(
    "/synthetic/scenarios/{scenario_id}/instantiate",
    response_model=BusinessCaseAggregate,
    status_code=status.HTTP_201_CREATED,
)
async def instantiate_synthetic_scenario(
    scenario_id: str,
    payload: InstantiateScenarioRequest,
    principal: PrincipalDep,
    service: CaseServiceDep,
) -> BusinessCaseAggregate:
    """Instantiate a reproducible synthetic case owned by the authenticated caller."""
    return service.instantiate_synthetic_scenario(
        scenario_id=scenario_id,
        principal=principal,
        apply_follow_up=payload.apply_follow_up,
    )


@router.get("/cases/{case_id}/escalations/{escalation_id}/pdf", response_class=Response)
async def download_escalation_pdf(
    case_id: str,
    escalation_id: str,
    expected_revision: int,
    principal: PrincipalDep,
    service: CaseServiceDep,
) -> Response:
    """Return a fresh, case-scoped review PDF without changing the case or its packs."""
    data = service.escalation_pdf(case_id, escalation_id, expected_revision, principal)
    return Response(
        content=data,
        media_type="application/pdf",
        headers={
            "Cache-Control": "private, no-store",
            "Content-Disposition": 'attachment; filename="RegReady-Review.pdf"',
        },
    )
