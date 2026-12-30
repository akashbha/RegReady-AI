"""Version 1 API endpoints for Phase 4 Knowledge Engine, Hybrid RAG, and DocIntel."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, UploadFile, status
from pydantic import BaseModel

from app.adapters.llm_adapter import ConfigurableLLMAdapter
from app.adapters.providers import get_llm_adapter, get_speech_adapter, get_storage_adapter
from app.adapters.speech_adapter import SarvamSpeechAdapter
from app.adapters.storage import PrivateDocumentStorage
from app.core.config import Settings, get_settings
from app.core.security import AuthPrincipal, UserRole, get_current_principal, require_roles
from app.modules.doc_intel import DocumentExtractionRecord
from app.modules.knowledge_engine import (
    OCRCapabilityReport,
    PermittedUseClass,
    RegulatorySourceRecord,
)
from app.repositories import get_case_repository
from app.repositories.knowledge_repo import get_knowledge_repository
from app.services.knowledge_doc_service import (
    DocumentExtractionActionResponse,
    KnowledgeDocService,
    KnowledgeQueryRequest,
    KnowledgeQueryResponse,
    ResolveExtractionRequest,
    SourceSupersedeResponse,
    SourceWithClausesResponse,
)

router = APIRouter(tags=["knowledge-and-docintel"])

PrincipalDep = Annotated[AuthPrincipal, Depends(get_current_principal)]
ReviewerOrAdminDep = Annotated[
    AuthPrincipal, Depends(require_roles(UserRole.REVIEWER, UserRole.ADMIN))
]
SettingsDep = Annotated[Settings, Depends(get_settings)]
SpeechDep = Annotated[SarvamSpeechAdapter, Depends(get_speech_adapter)]
LLMDep = Annotated[ConfigurableLLMAdapter, Depends(get_llm_adapter)]
StorageDep = Annotated[PrivateDocumentStorage, Depends(get_storage_adapter)]


def _get_knowledge_service(
    settings: SettingsDep,
    speech: SpeechDep,
    llm: LLMDep,
) -> KnowledgeDocService:
    return KnowledgeDocService(
        case_repo=get_case_repository(settings),
        knowledge_repo=get_knowledge_repository(settings),
        settings=settings,
        llm_adapter=llm,
        speech_adapter=speech,
    )


KnowledgeServiceDep = Annotated[KnowledgeDocService, Depends(_get_knowledge_service)]


class ReviewSourceRequest(BaseModel):
    approve: bool
    review_notes: str | None = None


@router.get("/sources", response_model=list[RegulatorySourceRecord])
async def list_regulatory_sources(
    principal: PrincipalDep,
    service: KnowledgeServiceDep,
) -> list[RegulatorySourceRecord]:
    """List SourceVault sources scoped to the active synthetic or official environment."""
    return await service.list_sources(principal=principal)


@router.get("/sources/{source_id}", response_model=SourceWithClausesResponse)
async def get_regulatory_source_detail(
    source_id: str,
    principal: PrincipalDep,
    service: KnowledgeServiceDep,
) -> SourceWithClausesResponse:
    """Fetch source metadata along with clause-aware chunks and embedding dimensions."""
    return await service.get_source_with_clauses(source_id=source_id, principal=principal)


@router.post(
    "/sources/ingest",
    response_model=SourceWithClausesResponse,
    status_code=status.HTTP_201_CREATED,
)
async def ingest_regulatory_source(
    principal: ReviewerOrAdminDep,
    service: KnowledgeServiceDep,
    source_code: Annotated[str, Form(...)],
    title: Annotated[str, Form(...)],
    issuing_authority: Annotated[str, Form(...)],
    version_label: Annotated[str, Form(...)],
    document_type: Annotated[str, Form()] = "synthetic_fixture",
    jurisdiction: Annotated[str, Form()] = "India",
    language: Annotated[str, Form()] = "en-IN",
    official_url: Annotated[str | None, Form()] = None,
    publication_date: Annotated[date | None, Form()] = None,
    effective_date: Annotated[date | None, Form()] = None,
    permitted_use: Annotated[PermittedUseClass, Form()] = PermittedUseClass.SYNTHETIC_DEV,
    journey_code: Annotated[str, Form()] = "SYNTHETIC-MSME-REG-2026",
    is_synthetic: Annotated[bool, Form()] = True,
    raw_text: Annotated[str | None, Form()] = None,
    generate_embeddings: Annotated[bool, Form()] = True,
    file: Annotated[UploadFile | None, File()] = None,
) -> SourceWithClausesResponse:
    """Register a SourceVault document (PDF upload or text), chunk clauses, and embed."""
    file_bytes = await file.read() if file is not None else None
    return await service.register_and_ingest_source(
        principal=principal,
        source_code=source_code,
        title=title,
        issuing_authority=issuing_authority,
        version_label=version_label,
        document_type=document_type,
        jurisdiction=jurisdiction,
        language=language,
        official_url=official_url,
        publication_date=publication_date,
        effective_date=effective_date,
        permitted_use=permitted_use,
        journey_code=journey_code,
        is_synthetic=is_synthetic,
        file_bytes=file_bytes,
        raw_text=raw_text,
        generate_embeddings=generate_embeddings,
    )


@router.post("/sources/canonical-manifest/draft", response_model=SourceWithClausesResponse)
async def register_canonical_manifest_draft(
    principal: ReviewerOrAdminDep,
    service: KnowledgeServiceDep,
) -> SourceWithClausesResponse:
    """Create or inspect the exact synthetic manifest without provider calls or activation."""
    return await service.register_canonical_manifest_draft(principal=principal)


@router.post("/sources/{source_id}/review", response_model=RegulatorySourceRecord)
async def review_regulatory_source(
    source_id: str,
    payload: ReviewSourceRequest,
    principal: ReviewerOrAdminDep,
    service: KnowledgeServiceDep,
) -> RegulatorySourceRecord:
    """Reviewer/Admin transition from draft -> reviewed or rejected."""
    return await service.review_source(
        source_id=source_id,
        principal=principal,
        approve=payload.approve,
        review_notes=payload.review_notes,
    )


@router.post("/sources/{source_id}/activate", response_model=RegulatorySourceRecord)
async def activate_regulatory_source(
    source_id: str,
    principal: ReviewerOrAdminDep,
    service: KnowledgeServiceDep,
) -> RegulatorySourceRecord:
    """Reviewer/Admin transition from reviewed -> active after isolation guards."""
    return await service.activate_source(source_id=source_id, principal=principal)


@router.post("/sources/{source_id}/supersede", response_model=SourceSupersedeResponse)
async def supersede_regulatory_source(
    source_id: str,
    principal: ReviewerOrAdminDep,
    service: KnowledgeServiceDep,
    new_version_label: Annotated[str, Form(...)],
    new_raw_text: Annotated[str | None, Form()] = None,
    activate_new_source: Annotated[bool, Form()] = False,
    review_notes: Annotated[str | None, Form()] = None,
    file: Annotated[UploadFile | None, File()] = None,
) -> SourceSupersedeResponse:
    """Supersede an active/reviewed source and flag affected PathDelta rules for review."""
    file_bytes = await file.read() if file is not None else None
    return await service.supersede_source(
        old_source_id=source_id,
        principal=principal,
        new_version_label=new_version_label,
        new_raw_text=new_raw_text,
        new_file_bytes=file_bytes,
        activate_new_source=activate_new_source,
        review_notes=review_notes,
    )


@router.get("/ocr/capabilities", response_model=OCRCapabilityReport)
def get_ocr_capabilities(
    principal: PrincipalDep,
    service: KnowledgeServiceDep,
) -> OCRCapabilityReport:
    """Inspect real EN/HI/KN OCR availability without fabricating backend status."""
    _ = principal
    return service.inspect_ocr_capabilities()


@router.post("/knowledge/query", response_model=KnowledgeQueryResponse)
async def query_knowledge_engine(
    payload: KnowledgeQueryRequest,
    principal: PrincipalDep,
    service: KnowledgeServiceDep,
) -> KnowledgeQueryResponse:
    """Execute Hybrid RAG (pgvector + FTS + RRF) with strict CitationGuard verification."""
    return await service.query_knowledge(principal=principal, req=payload)


@router.post(
    "/cases/{case_id}/files/{document_id}/extract",
    response_model=DocumentExtractionActionResponse,
)
async def extract_uploaded_case_document(
    case_id: str,
    document_id: str,
    principal: PrincipalDep,
    service: KnowledgeServiceDep,
    storage: StorageDep,
) -> DocumentExtractionActionResponse:
    """Extract structured candidate facts and detect discrepancies for an uploaded document."""
    return await service.extract_case_document(
        case_id=case_id,
        document_id=document_id,
        principal=principal,
        storage=storage,
    )


@router.get(
    "/cases/{case_id}/extractions",
    response_model=list[DocumentExtractionRecord],
)
async def list_case_document_extractions(
    case_id: str,
    principal: PrincipalDep,
    service: KnowledgeServiceDep,
) -> list[DocumentExtractionRecord]:
    """List DocIntel extractions, quality alerts, and speech-vs-doc discrepancies."""
    return service.list_case_extractions(case_id=case_id, principal=principal)


@router.post(
    "/cases/{case_id}/extractions/{extraction_id}/resolve",
    response_model=DocumentExtractionActionResponse,
)
async def resolve_case_document_extraction(
    case_id: str,
    extraction_id: str,
    payload: ResolveExtractionRequest,
    principal: PrincipalDep,
    service: KnowledgeServiceDep,
) -> DocumentExtractionActionResponse:
    """User-confirmed acceptance, conflict flagging, or rejection triggering PathDelta."""
    return await service.resolve_document_extraction(
        case_id=case_id,
        extraction_id=extraction_id,
        principal=principal,
        req=payload,
    )


@router.get("/evaluation/knowledge-benchmarks")
async def get_recorded_knowledge_benchmarks(principal: ReviewerOrAdminDep) -> dict[str, Any]:
    """Return genuinely recorded Phase 3/4/7 benchmark JSON artifacts (Reviewer/Admin only)."""
    _ = principal
    bench_dir = Path(__file__).resolve().parents[3] / "benchmarks"
    retrieval_file = bench_dir / "latest_retrieval_eval_results.json"
    voice_file = bench_dir / "latest_voice_benchmark_results.json"
    phase7_file = bench_dir / "latest_phase7_evaluation_report.json"
    human_manifest_file = bench_dir / "human_benchmark_manifest.json"

    import json

    retrieval_data = (
        json.loads(retrieval_file.read_text(encoding="utf-8"))
        if retrieval_file.exists()
        else None
    )
    voice_data = (
        json.loads(voice_file.read_text(encoding="utf-8"))
        if voice_file.exists()
        else None
    )
    phase7_data = (
        json.loads(phase7_file.read_text(encoding="utf-8"))
        if phase7_file.exists()
        else None
    )
    human_count = 0
    if human_manifest_file.is_file():
        h_raw = json.loads(human_manifest_file.read_text(encoding="utf-8"))
        human_count = sum(
            1
            for item in h_raw.get("utterances", [])
            if item.get("audio_origin") == "human_recorded"
        )
    return {
        "metrics_available": bool(retrieval_data or voice_data or phase7_data),
        "retrieval_benchmark": retrieval_data,
        "voice_benchmark": voice_data,
        "phase7_latest_report": phase7_data,
        "human_voice_recordings_count": human_count,
        "human_voice_evaluation_status": (
            "completed" if human_count > 0 else "pending_consenting_speakers"
        ),
    }
