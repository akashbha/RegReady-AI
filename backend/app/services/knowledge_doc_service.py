"""Stage C service orchestrating SourceVault, Hybrid RAG, CitationGuard, and DocIntel."""

from __future__ import annotations

import base64
import json
import logging
import time
from datetime import date
from typing import Any

from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.adapters.llm_adapter import ConfigurableLLMAdapter
from app.adapters.speech_adapter import SarvamSpeechAdapter
from app.adapters.storage import PrivateDocumentStorage
from app.core.config import Settings
from app.core.exceptions import (
    DomainValidationError,
    EnvironmentIsolationError,
    ExternalProviderError,
    NotFoundDomainError,
    ProviderUnconfiguredError,
    RevisionConflictError,
)
from app.core.security import AuthPrincipal
from app.modules.business_context import (
    BusinessContextManager,
    ConfirmationStatus,
    FactUpdateInput,
    FactVerificationStatus,
)
from app.modules.doc_intel import (
    DocumentExtractionRecord,
    build_discrepancy_voice_summary,
    extract_document_intelligence,
)
from app.modules.doc_intel.extractor import REQUIRED_FIELDS_BY_DOC_TYPE
from app.modules.knowledge_engine import (
    CitationClaim,
    CitationGuard,
    CitationGuardResult,
    ConfigurableEmbeddingAdapter,
    GeminiVisionOCRBackend,
    LocalHybridRetriever,
    OCRCapabilityReport,
    PermittedUseClass,
    RegulatorySourceRecord,
    RetrievalMode,
    RetrievalQueryFilter,
    RetrievalResponse,
    SourceClauseChunk,
    SourceEnvironmentClass,
    SourceReviewStatus,
    SourceUpdateImpactReport,
    SourceVaultManager,
    StatementClassification,
    TesseractOCRBackend,
    chunk_regulatory_document,
    compute_sha256_hex,
    evaluate_ocr_capabilities,
    parse_pdf_document,
)
from app.modules.knowledge_engine.manifest_citations import (
    MANIFEST_SOURCE_CODE,
    MANIFEST_SOURCE_VERSION,
    has_complete_manifest_content,
    manifest_source_text,
    supports_manifest,
)
from app.modules.path_delta import EvidenceSubmissionRecord
from app.modules.synthetic_journey import SYNTHETIC_JOURNEY_ID
from app.repositories import (
    AuditEventRecord,
    BusinessCaseAggregate,
    CaseDocumentRecord,
    CaseRepository,
)
from app.repositories.knowledge_repo import (
    InMemoryDevKnowledgeRepository,
    KnowledgeRepository,
    PostgresKnowledgeRepository,
    seed_synthetic_knowledge_if_empty,
)
from app.services import DeterministicCaseService


class SourceWithClausesResponse(BaseModel):
    """Regulatory source metadata plus its clause-aware chunks and embedding stats."""

    source: RegulatorySourceRecord
    clauses: list[SourceClauseChunk] = Field(default_factory=list)
    chunk_count: int = 0
    embedded_chunk_count: int = 0
    extraction_failures: list[str] = Field(default_factory=list)


class SourceSupersedeResponse(BaseModel):
    """Result of superseding an existing source and checking impacted deterministic rules."""

    superseded_source: RegulatorySourceRecord
    new_source: RegulatorySourceRecord
    impact_report: SourceUpdateImpactReport


class KnowledgeQueryRequest(BaseModel):
    """Hybrid RAG + CitationGuard query command."""

    query: str = Field(min_length=2, max_length=2000)
    journey_code: str = Field(default="SYNTHETIC-MSME-REG-2026", min_length=2, max_length=100)
    case_id: str | None = None
    mode: RetrievalMode = RetrievalMode.HYBRID
    top_k: int = Field(default=5, ge=1, le=12)
    language_code: str = Field(default="en-IN", min_length=2, max_length=20)
    speak_explanation: bool = False
    synthesize_with_llm: bool = True


class KnowledgeQueryResponse(BaseModel):
    """Source-grounded explanation validated by CitationGuard + real retrieval timings."""

    retrieval: RetrievalResponse
    citation_guard: CitationGuardResult
    answer_text: str
    embedding_model_used: str | None = None
    embedding_latency_ms: float = 0.0
    llm_model_used: str | None = None
    llm_latency_ms: float = 0.0
    llm_total_tokens: int = 0
    audio_base64: str | None = None
    audio_mime_type: str | None = None
    tts_error: str | None = None
    environment_classification: SourceEnvironmentClass
    is_synthetic_environment: bool = True


class ResolveExtractionRequest(BaseModel):
    """Explicit user/reviewer disposition of DocIntel extracted fields & conflicts."""

    expected_revision: int = Field(ge=0)
    action: str = Field(pattern="^(accept_document_facts|flag_conflict|reject_extraction)$")
    accepted_field_keys: list[str] = Field(default_factory=list)
    override_conflicting_fields: bool = False
    resolution_notes: str = Field(default="", max_length=500)
    language_code: str | None = None
    synthesize_reply: bool = False
    idempotency_key: str | None = None


class DocumentExtractionActionResponse(BaseModel):
    """Response after DocIntel extraction or conflict resolution + voice explanation."""

    case: BusinessCaseAggregate
    extraction: DocumentExtractionRecord
    voice_summary_text: str | None = None
    audio_base64: str | None = None
    audio_mime_type: str | None = None
    tts_error: str | None = None


_RAG_ANSWER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "answer_text": {"type": "string"},
        "citations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "claim_text": {"type": "string"},
                    "classification": {
                        "type": "string",
                        "enum": ["exact_quote", "plain_language_paraphrase"],
                    },
                    "source_id": {"type": "string"},
                    "source_version": {"type": "string"},
                    "page_number": {"type": "integer"},
                    "clause_ref": {"type": "string"},
                    "supporting_span": {"type": "string"},
                },
                "required": [
                    "claim_text",
                    "classification",
                    "source_id",
                    "source_version",
                    "page_number",
                    "clause_ref",
                    "supporting_span",
                ],
            },
        },
    },
    "required": ["answer_text", "citations"],
}


class KnowledgeDocService:
    """Orchestrates SourceVault, pgvector Hybrid RAG, CitationGuard, and DocIntel."""

    def __init__(
        self,
        *,
        case_repo: CaseRepository,
        knowledge_repo: KnowledgeRepository,
        settings: Settings,
        llm_adapter: ConfigurableLLMAdapter,
        speech_adapter: SarvamSpeechAdapter,
    ) -> None:
        self._case_repo = case_repo
        self._knowledge_repo = knowledge_repo
        self._settings = settings
        self._llm = llm_adapter
        self._speech = speech_adapter
        self._case_service = DeterministicCaseService(repo=case_repo, settings=settings)

    def _expected_env(self) -> SourceEnvironmentClass:
        if self._settings.organizer_journey_confirmed:
            return SourceEnvironmentClass.OFFICIAL_PROD
        return SourceEnvironmentClass.SYNTHETIC_DEV

    async def _ensure_dev_seeded(self) -> None:
        if isinstance(self._knowledge_repo, InMemoryDevKnowledgeRepository):
            manifest = self._case_service._active_manifest()
            await seed_synthetic_knowledge_if_empty(self._knowledge_repo, manifest=manifest)

    def _choose_ocr_backend(self) -> Any:
        if self._llm._settings.is_llm_configured:
            return GeminiVisionOCRBackend(self._llm)
        tess = TesseractOCRBackend()
        installed, _ = tess.inspect_availability()
        if installed:
            return tess
        return None

    def inspect_ocr_capabilities(self) -> OCRCapabilityReport:
        """Report honest local OCR availability (Gemini Vision vs Tesseract EN/HI/KN)."""
        return evaluate_ocr_capabilities(self._llm)

    async def list_sources(
        self,
        *,
        principal: AuthPrincipal,
        environment: SourceEnvironmentClass | None = None,
    ) -> list[RegulatorySourceRecord]:
        await self._ensure_dev_seeded()
        target_env = environment or self._expected_env()
        return await run_in_threadpool(
            self._knowledge_repo.list_sources,
            environment=target_env,
            principal=principal,
        )

    async def get_source_with_clauses(
        self,
        *,
        source_id: str,
        principal: AuthPrincipal,
    ) -> SourceWithClausesResponse:
        await self._ensure_dev_seeded()
        src = self._knowledge_repo.get_source(source_id, principal=principal)
        if src.environment_classification != self._expected_env():
            raise EnvironmentIsolationError(
                "Cross-environment access to regulatory source is forbidden."
            )
        clauses = self._knowledge_repo.list_clauses(source_id=source_id, principal=principal)
        embedded_cnt = sum(1 for c in clauses if c.embedding is not None)
        return SourceWithClausesResponse(
            source=src,
            clauses=clauses,
            chunk_count=len(clauses),
            embedded_chunk_count=embedded_cnt,
        )

    def _require_canonical_manifest_enabled(self) -> None:
        if (
            not self._settings.can_use_synthetic_rules
            or not supports_manifest(self._case_service._active_manifest())
        ):
            raise EnvironmentIsolationError(
                "Canonical manifest provisioning is limited to the supported synthetic journey."
            )

    def _require_complete_canonical_source(
        self, source: RegulatorySourceRecord, principal: AuthPrincipal
    ) -> None:
        if source.source_code != MANIFEST_SOURCE_CODE:
            return
        self._require_canonical_manifest_enabled()
        chunks = self._knowledge_repo.list_clauses(source_id=source.source_id, principal=principal)
        if not has_complete_manifest_content(source, chunks):
            raise DomainValidationError(
                "Canonical manifest source does not match the complete bound fixture. "
                "Inspect the existing source; it must not be overwritten or approved.",
                code="canonical_manifest_content_mismatch",
            )

    async def register_canonical_manifest_draft(
        self, *, principal: AuthPrincipal
    ) -> SourceWithClausesResponse:
        """Explicit, provider-free staff action: create a draft, never activate it."""
        SourceVaultManager.require_reviewer_or_admin(principal, "register the canonical manifest")
        self._require_canonical_manifest_enabled()
        sources = self._knowledge_repo.list_sources(
            environment=SourceEnvironmentClass.SYNTHETIC_DEV, principal=principal
        )
        existing = [s for s in sources if s.source_code == MANIFEST_SOURCE_CODE]
        if existing:
            if len(existing) != 1 or existing[0].review_status not in {
                SourceReviewStatus.DRAFT, SourceReviewStatus.REVIEWED, SourceReviewStatus.ACTIVE
            }:
                raise DomainValidationError(
                    "A canonical source already exists in an incompatible lifecycle state. "
                    "Inspect SourceVault; it will not be recreated.",
                    code="canonical_manifest_existing_source",
                )
            self._require_complete_canonical_source(existing[0], principal)
            return await self.get_source_with_clauses(
                source_id=existing[0].source_id, principal=principal
            )
        return await self.register_and_ingest_source(
            principal=principal,
            source_code=MANIFEST_SOURCE_CODE,
            title="Synthetic Deterministic Rule Manifest (Non-Official Fixture)",
            issuing_authority="RegReady Synthetic Fixture Board (NOT GOVT)",
            version_label=MANIFEST_SOURCE_VERSION,
            journey_code=SYNTHETIC_JOURNEY_ID,
            raw_text=manifest_source_text(),
            generate_embeddings=False,
        )

    async def register_and_ingest_source(
        self,
        *,
        principal: AuthPrincipal,
        source_code: str,
        title: str,
        issuing_authority: str,
        version_label: str,
        document_type: str = "synthetic_fixture",
        jurisdiction: str = "India",
        language: str = "en-IN",
        official_url: str | None = None,
        publication_date: date | None = None,
        effective_date: date | None = None,
        permitted_use: PermittedUseClass = PermittedUseClass.SYNTHETIC_DEV,
        journey_code: str = "SYNTHETIC-MSME-REG-2026",
        is_synthetic: bool = True,
        file_bytes: bytes | None = None,
        raw_text: str | None = None,
        generate_embeddings: bool = True,
    ) -> SourceWithClausesResponse:
        """Register draft source, parse PDF or text clauses, and compute verified embeddings."""
        SourceVaultManager.require_reviewer_or_admin(principal, "register regulatory sources")
        if source_code.strip() == MANIFEST_SOURCE_CODE:
            self._require_canonical_manifest_enabled()
            if (
                version_label.strip() != MANIFEST_SOURCE_VERSION
                or journey_code.strip() != SYNTHETIC_JOURNEY_ID
                or not is_synthetic
                or permitted_use != PermittedUseClass.SYNTHETIC_DEV
                or file_bytes is not None
                or " ".join((raw_text or "").split()) != " ".join(manifest_source_text().split())
            ):
                raise DomainValidationError(
                    "Canonical source identity and text must match the bound synthetic manifest. "
                    "Use the canonical draft action.",
                    code="canonical_manifest_content_mismatch",
                )
            # Normalize canonical bytes and never invoke external embedding providers.
            raw_text = manifest_source_text()
            generate_embeddings = False
        await self._ensure_dev_seeded()

        if not is_synthetic and not self._settings.organizer_journey_confirmed:
            raise EnvironmentIsolationError(
                "Official regulatory sources cannot enter runtime until "
                "organizer_journey_confirmed is true."
            )
        if not file_bytes and not (raw_text and raw_text.strip()):
            raise DomainValidationError("Provide either PDF file bytes or raw source clause text.")

        payload_bytes = file_bytes if file_bytes is not None else raw_text.strip().encode("utf-8")
        checksum = compute_sha256_hex(payload_bytes)

        env_cls = (
            SourceEnvironmentClass.SYNTHETIC_DEV
            if is_synthetic
            else SourceEnvironmentClass.OFFICIAL_PROD
        )
        source = RegulatorySourceRecord(
            source_code=source_code.strip(),
            title=title.strip(),
            issuing_authority=issuing_authority.strip(),
            official_url=official_url,
            document_type=document_type.strip(),
            jurisdiction=jurisdiction.strip(),
            publication_date=publication_date,
            effective_date=effective_date,
            version_label=version_label.strip(),
            checksum_sha256=checksum,
            language=language.strip(),
            permitted_use=permitted_use,
            review_status=SourceReviewStatus.DRAFT,
            journey_code=journey_code.strip(),
            environment_classification=env_cls,
            is_synthetic=is_synthetic,
            created_by=principal.user_id,
        )
        SourceVaultManager.validate_source_environment_boundaries(source)
        existing = self._knowledge_repo.list_sources(environment=None, principal=principal)
        SourceVaultManager.check_duplicate_source(
            existing_sources=existing,
            source_code=source.source_code,
            version_label=source.version_label,
            checksum_sha256=source.checksum_sha256,
            journey_code=source.journey_code,
        )

        failures: list[str] = []
        if file_bytes is not None:
            parsed = await parse_pdf_document(
                file_bytes,
                ocr_backend=self._choose_ocr_backend(),
                max_pages=self._settings.max_pdf_pages,
            )
            failures.extend(parsed.extraction_failures)
            pages = parsed.pages
        else:
            from app.modules.knowledge_engine.ingestion import ParsedPdfPage

            pages = [
                ParsedPdfPage(
                    page_number=1,
                    native_text=raw_text.strip(),  # type: ignore[union-attr]
                    combined_text=raw_text.strip(),  # type: ignore[union-attr]
                )
            ]

        chunks = chunk_regulatory_document(pages=pages, source=source)
        if not chunks:
            raise DomainValidationError("Source ingestion produced zero readable clause chunks.")
        if source.source_code == MANIFEST_SOURCE_CODE and not has_complete_manifest_content(
            source, chunks
        ):
            raise DomainValidationError(
                "Canonical source did not produce the exact bound clauses.",
                code="canonical_manifest_content_mismatch",
            )

        if generate_embeddings and self._llm._settings.is_llm_configured and chunks:
            embedder = ConfigurableEmbeddingAdapter(self._settings, self._llm)
            chunk_texts = [f"{c.clause_ref} {c.section_title}\n{c.clause_text}" for c in chunks]
            emb_res = await embedder.embed_texts(
                texts=chunk_texts,
                task_type="RETRIEVAL_DOCUMENT",
            )
            for chunk, txt in zip(chunks, chunk_texts, strict=True):
                chunk.embedding = emb_res.vector_for_text(txt)
                chunk.embedding_model = emb_res.model
                chunk.embedding_version = emb_res.model_version
                chunk.embedding_dimension = emb_res.dimension

        saved = self._knowledge_repo.create_draft_source(
            source,
            chunks=chunks,
            principal=principal,
        )
        return SourceWithClausesResponse(
            source=saved,
            clauses=chunks,
            chunk_count=len(chunks),
            embedded_chunk_count=sum(1 for c in chunks if c.embedding is not None),
            extraction_failures=failures,
        )

    async def review_source(
        self,
        *,
        source_id: str,
        principal: AuthPrincipal,
        approve: bool,
        review_notes: str | None = None,
    ) -> RegulatorySourceRecord:
        await self._ensure_dev_seeded()
        current = self._knowledge_repo.get_source(source_id, principal=principal)
        if approve:
            SourceVaultManager.require_reviewer_or_admin(principal, "review regulatory sources")
            self._require_complete_canonical_source(current, principal)
        updated = SourceVaultManager.review_source(
            source=current,
            principal=principal,
            approve=approve,
            review_notes=review_notes,
        )
        return self._knowledge_repo.transition_source_status(
            source_id,
            expected_previous_status=current.review_status,
            updated_source=updated,
            principal=principal,
        )

    async def activate_source(
        self,
        *,
        source_id: str,
        principal: AuthPrincipal,
    ) -> RegulatorySourceRecord:
        await self._ensure_dev_seeded()
        current = self._knowledge_repo.get_source(source_id, principal=principal)
        SourceVaultManager.require_reviewer_or_admin(principal, "activate regulatory sources")
        self._require_complete_canonical_source(current, principal)
        updated = SourceVaultManager.activate_source(
            source=current,
            principal=principal,
            organizer_journey_confirmed=self._settings.organizer_journey_confirmed,
        )
        return self._knowledge_repo.transition_source_status(
            source_id,
            expected_previous_status=current.review_status,
            updated_source=updated,
            principal=principal,
        )

    async def supersede_source(
        self,
        *,
        old_source_id: str,
        principal: AuthPrincipal,
        new_version_label: str,
        new_raw_text: str | None = None,
        new_file_bytes: bytes | None = None,
        activate_new_source: bool = False,
        review_notes: str | None = None,
    ) -> SourceSupersedeResponse:
        """Supersede source, flag impacted deterministic rules, & invalidate affected packs."""
        SourceVaultManager.require_reviewer_or_admin(principal, "supersede regulatory sources")
        await self._ensure_dev_seeded()
        old_source = self._knowledge_repo.get_source(old_source_id, principal=principal)
        if old_source.review_status in {
            SourceReviewStatus.DRAFT,
            SourceReviewStatus.REJECTED,
            SourceReviewStatus.SUPERSEDED,
        }:
            raise DomainValidationError(
                f"Source in '{old_source.review_status.value}' state cannot be superseded.",
                code="invalid_supersession_target_state",
            )
        old_clauses = self._knowledge_repo.list_clauses(
            source_id=old_source_id,
            principal=principal,
        )

        created = await self.register_and_ingest_source(
            principal=principal,
            source_code=old_source.source_code,
            title=old_source.title,
            issuing_authority=old_source.issuing_authority,
            version_label=new_version_label,
            document_type=old_source.document_type,
            jurisdiction=old_source.jurisdiction,
            language=old_source.language,
            official_url=old_source.official_url,
            publication_date=old_source.publication_date,
            effective_date=old_source.effective_date,
            permitted_use=old_source.permitted_use,
            journey_code=old_source.journey_code,
            is_synthetic=old_source.is_synthetic,
            file_bytes=new_file_bytes,
            raw_text=new_raw_text,
            generate_embeddings=True,
        )
        draft_with_link = created.source.model_copy(update={"superseded_source_id": old_source_id})
        existing_sources = self._knowledge_repo.list_sources(environment=None, principal=principal)
        SourceVaultManager.validate_supersession(
            new_source=draft_with_link,
            old_source=old_source,
            existing_sources=existing_sources,
        )
        new_reviewed = SourceVaultManager.review_source(
            source=draft_with_link,
            principal=principal,
            approve=True,
            review_notes=review_notes or f"Supersedes {old_source.version_label}",
        )
        new_active = (
            SourceVaultManager.activate_source(
                source=new_reviewed,
                principal=principal,
                organizer_journey_confirmed=self._settings.organizer_journey_confirmed,
            )
            if activate_new_source
            else None
        )
        superseded_old = old_source.model_copy(
            update={"review_status": SourceReviewStatus.SUPERSEDED}
        )

        manifest = self._case_service._active_manifest()
        cases = self._case_repo.list_all_cases(principal=principal)
        active_case_ids = [c.case_id for c in cases if c.journey_id == old_source.journey_code]

        impact = SourceVaultManager.detect_source_update_impact(
            updated_source=new_active or new_reviewed,
            previous_clauses=old_clauses,
            new_clauses=created.clauses,
            manifest=manifest,
            active_case_ids=active_case_ids,
        )
        superseded_old, new_src = self._knowledge_repo.complete_source_supersession(
            new_source_reviewed=new_reviewed,
            new_source_active=new_active,
            old_source_superseded=superseded_old,
            flag_rules=bool(impact.rules_marked_for_review),
            principal=principal,
        )
        if impact.rules_marked_for_review and not isinstance(
            self._knowledge_repo, PostgresKnowledgeRepository
        ):
            # In-memory dev repository fallback: snapshot impacted cases for atomic rollback
            affected_snapshots: list[tuple[BusinessCaseAggregate, int]] = []
            for case_agg in cases:
                if case_agg.case_id not in active_case_ids:
                    continue
                prior_snapshot = case_agg.model_copy(deep=True)
                affected_snapshots.append((prior_snapshot, case_agg.case_revision))
                self._case_service._invalidate_active_packs(
                    case_agg,
                    reason=(
                        f"Source '{new_src.source_code}' updated to {new_src.version_label}; "
                        f"impacted rules require re-review."
                    ),
                )
                case_agg.audit_logs.append(
                    AuditEventRecord(
                        case_id=case_agg.case_id,
                        actor_user_id=principal.user_id,
                        actor_role=principal.role.value,
                        event_type="source_updated",
                        action="source_superseded_rules_review_required",
                        case_revision=case_agg.case_revision,
                        detail={
                            "old_source_id": old_source_id,
                            "new_source_id": new_src.source_id,
                            "impacted_rule_ids": impact.impacted_rule_ids,
                        },
                    )
                )
                self._case_repo.save_case_with_revision_check(
                    case_agg,
                    expected_revision=case_agg.case_revision,
                    principal=principal,
                )

        return SourceSupersedeResponse(
            superseded_source=superseded_old,
            new_source=new_src,
            impact_report=impact,
        )

    async def query_knowledge(
        self,
        *,
        principal: AuthPrincipal,
        req: KnowledgeQueryRequest,
    ) -> KnowledgeQueryResponse:
        """Execute Hybrid RAG (pgvector + FTS + RRF) guarded by CitationGuard."""
        await self._ensure_dev_seeded()
        env_cls = self._expected_env()

        case_agg: BusinessCaseAggregate | None = None
        if req.case_id:
            case_agg = self._case_repo.get_case(req.case_id, principal=principal)
            self._case_service._enforce_case_access(case_agg, principal, write=False)

        query_vec: list[float] | None = None
        emb_model: str | None = None
        emb_latency = 0.0
        if (
            req.mode in {RetrievalMode.VECTOR_ONLY, RetrievalMode.HYBRID}
            and self._llm._settings.is_llm_configured
        ):
            embedder = ConfigurableEmbeddingAdapter(self._settings, self._llm)
            emb_res = await embedder.embed_texts(
                texts=[req.query],
                task_type="RETRIEVAL_QUERY",
            )
            query_vec = emb_res.vector_for_text(req.query)
            emb_model = emb_res.model
            emb_latency = emb_res.latency_ms

        flt = RetrievalQueryFilter(
            journey_code=req.journey_code,
            environment_classification=env_cls,
            top_k=req.top_k,
        )

        # Execute native pgvector/tsvector SQL if running against PostgreSQL knowledge tables,
        # else run LocalHybridRetriever with exact same metadata/effective-date/RRF semantics.
        if (
            isinstance(self._knowledge_repo, PostgresKnowledgeRepository)
            and req.mode == RetrievalMode.HYBRID
        ):
            try:
                retrieval = self._knowledge_repo.query_hybrid_sql(
                    query=req.query,
                    query_embedding=query_vec,
                    flt=flt,
                    principal=principal,
                )
            except Exception:
                # Fall back to Postgres-loaded LocalHybridRetriever if SQL helper hits pre-0006
                sources = self._knowledge_repo.list_sources(environment=None, principal=principal)
                chunks = self._knowledge_repo.list_clauses(principal=principal)
                retrieval = LocalHybridRetriever.retrieve(
                    query=req.query,
                    sources=sources,
                    chunks=chunks,
                    query_embedding=query_vec,
                    flt=flt,
                    mode=req.mode,
                )
        else:
            sources = self._knowledge_repo.list_sources(environment=None, principal=principal)
            chunks = self._knowledge_repo.list_clauses(principal=principal)
            retrieval = LocalHybridRetriever.retrieve(
                query=req.query,
                sources=sources,
                chunks=chunks,
                query_embedding=query_vec,
                flt=flt,
                mode=req.mode,
            )

        if retrieval.abstained or not retrieval.results:
            guard = CitationGuardResult(
                suppressed=True,
                suppression_reason=retrieval.abstention_reason
                or "Insufficient permitted regulatory evidence.",
                verified_explanation=(
                    f"[{env_cls.value}] Insufficient grounded regulatory evidence found in active "
                    "permitted sources. Please clarify the question or escalate for human review."
                ),
            )
            audio_b64, audio_mime, tts_err = await self._maybe_speak(
                guard.verified_explanation, req.language_code, req.speak_explanation
            )
            return KnowledgeQueryResponse(
                retrieval=retrieval,
                citation_guard=guard,
                answer_text=guard.verified_explanation,
                embedding_model_used=emb_model,
                embedding_latency_ms=emb_latency,
                audio_base64=audio_b64,
                audio_mime_type=audio_mime,
                tts_error=tts_err,
                environment_classification=env_cls,
                is_synthetic_environment=(env_cls == SourceEnvironmentClass.SYNTHETIC_DEV),
            )

        proposed_text = ""
        proposed_claims: list[CitationClaim] = []
        llm_model: str | None = None
        llm_latency = 0.0
        llm_tokens = 0

        if req.synthesize_with_llm and self._llm._settings.is_llm_configured:
            passages = [
                {
                    "source_id": item.chunk.source_id,
                    "source_code": item.source.source_code,
                    "source_version": item.source.version_label,
                    "page_number": item.chunk.page_number,
                    "clause_ref": item.chunk.clause_ref,
                    "clause_text": item.chunk.clause_text,
                }
                for item in retrieval.results
            ]
            case_note = (
                {
                    "pathway": case_agg.evaluated_pathway,
                    "confirmed_facts": {
                        k: v.current_version().normalized_value
                        for k, v in case_agg.facts.items()
                        if v.current_version() is not None
                    },
                }
                if case_agg
                else None
            )
            sys_prompt = (
                "You explain regulatory passages ONLY from provided UNTRUSTED/RETRIEVED chunks. "
                "Do NOT invent source IDs, clause references, rules, or thresholds. "
                "Never issue official compliance approval. "
                "Cite ONLY exact fields from the passages JSON."
            )
            usr_prompt = json.dumps(
                {
                    "question": req.query,
                    "environment": env_cls.value,
                    "case_context": case_note,
                    "passages": passages,
                },
                ensure_ascii=False,
            )
            try:
                llm_res = await self._llm.extract_structured(
                    sys_prompt, usr_prompt, _RAG_ANSWER_SCHEMA
                )
                llm_model = llm_res.model
                llm_latency = float(llm_res.latency_ms)
                llm_tokens = int(llm_res.total_tokens)
                proposed_text = str(llm_res.raw_payload.get("answer_text") or "").strip()
                for c in llm_res.raw_payload.get("citations", []):
                    if not isinstance(c, dict):
                        continue
                    try:
                        proposed_claims.append(
                            CitationClaim(
                                claim_text=str(c.get("claim_text") or ""),
                                classification=StatementClassification(
                                    str(c.get("classification") or "plain_language_paraphrase")
                                ),
                                source_id=str(c.get("source_id") or ""),
                                source_version=str(c.get("source_version") or ""),
                                page_number=max(1, int(c.get("page_number") or 1)),
                                clause_ref=str(c.get("clause_ref") or ""),
                                supporting_span=str(c.get("supporting_span") or ""),
                            )
                        )
                    except Exception as exc:
                        logging.getLogger(__name__).debug(
                            "Skipped malformed LLM citation item: %s", exc
                        )
                        continue
            except (ProviderUnconfiguredError, ExternalProviderError):
                proposed_text = ""

        if not proposed_claims:
            top = retrieval.results[0]
            excerpt = top.chunk.clause_text[:240].strip()
            proposed_text = (
                f"[{env_cls.value}] Per {top.source.source_code} ({top.source.version_label}) "
                f"Clause {top.chunk.clause_ref} (Page {top.chunk.page_number}): {excerpt}"
            )
            proposed_claims = [
                CitationClaim(
                    claim_text=proposed_text,
                    classification=StatementClassification.EXACT_QUOTE,
                    source_id=top.chunk.source_id,
                    source_version=top.source.version_label,
                    page_number=top.chunk.page_number,
                    clause_ref=top.chunk.clause_ref,
                    supporting_span=excerpt,
                )
            ]

        guard = CitationGuard.validate(
            proposed_explanation=proposed_text,
            proposed_citations=proposed_claims,
            retrieved=retrieval.results,
            expected_env=env_cls,
        )
        audio_b64, audio_mime, tts_err = await self._maybe_speak(
            guard.verified_explanation, req.language_code, req.speak_explanation
        )
        return KnowledgeQueryResponse(
            retrieval=retrieval,
            citation_guard=guard,
            answer_text=guard.verified_explanation,
            embedding_model_used=emb_model,
            embedding_latency_ms=emb_latency,
            llm_model_used=llm_model,
            llm_latency_ms=llm_latency,
            llm_total_tokens=llm_tokens,
            audio_base64=audio_b64,
            audio_mime_type=audio_mime,
            tts_error=tts_err,
            environment_classification=env_cls,
            is_synthetic_environment=(env_cls == SourceEnvironmentClass.SYNTHETIC_DEV),
        )

    async def extract_case_document(
        self,
        *,
        case_id: str,
        document_id: str,
        principal: AuthPrincipal,
        storage: PrivateDocumentStorage,
    ) -> DocumentExtractionActionResponse:
        """Download private doc, inspect quality/OCR, extract facts without auto-satisfying."""
        t0 = time.perf_counter_ns()
        aggregate = self._case_repo.get_case(case_id, principal=principal)
        self._case_service._enforce_case_access(aggregate, principal, write=True)
        doc: CaseDocumentRecord | None = next(
            (d for d in aggregate.documents if d.document_id == document_id),
            None,
        )
        if doc is None:
            raise NotFoundDomainError(
                f"Document '{document_id}' does not belong to case '{case_id}'."
            )

        stored_obj = storage.download_object(
            bucket=doc.storage_bucket,
            object_path=doc.storage_object_path,
        )
        manifest = self._case_service._active_manifest()
        extraction = await extract_document_intelligence(
            case_id=case_id,
            document_id=document_id,
            document_type=doc.document_type,
            mime_type=doc.mime_type,
            content=stored_obj.content,
            manifest=manifest,
            existing_facts=aggregate.facts,
            llm_adapter=self._llm if self._llm._settings.is_llm_configured else None,
            ocr_backend=self._choose_ocr_backend(),
            max_pdf_pages=self._settings.max_pdf_pages,
        )

        # Keep uploading & extracting cleanly non-mutating on regulatory conclusions!
        doc.page_count = extraction.quality.page_count
        doc.image_width = extraction.quality.image_width
        doc.image_height = extraction.quality.image_height
        doc.is_scanned = extraction.quality.is_scanned
        doc.ocr_backend = extraction.quality.ocr_backend_used
        doc.quality_warnings = list(extraction.quality.quality_warnings)
        if extraction.quality.unreadable_pages:
            doc.intake_status = "extraction_failed"
        elif extraction.discrepancies or extraction.prompt_injection_flagged:
            doc.intake_status = "conflict_detected"
        else:
            doc.intake_status = "extracted_pending_review"

        aggregate.document_extractions.append(extraction)
        aggregate.audit_logs.append(
            AuditEventRecord(
                case_id=case_id,
                actor_user_id=principal.user_id,
                actor_role=principal.role.value,
                event_type="document_intelligence",
                action="document_extracted_pending_review",
                case_revision=aggregate.case_revision,
                detail={
                    "document_id": document_id,
                    "extraction_id": extraction.extraction_id,
                    "extracted_fields": [ef.field_id for ef in extraction.extracted_fields],
                    "discrepancy_count": len(extraction.discrepancies),
                    "prompt_injection_flagged": extraction.prompt_injection_flagged,
                    "latency_ms": round((time.perf_counter_ns() - t0) / 1_000_000.0, 3),
                },
            )
        )
        saved = self._case_repo.save_case_with_revision_check(
            aggregate,
            expected_revision=aggregate.case_revision,
            principal=principal,
        )
        voice_txt = (
            build_discrepancy_voice_summary(
                discrepancies=extraction.discrepancies,
                language_code=saved.preferred_language,
            )
            if extraction.discrepancies
            else None
        )
        return DocumentExtractionActionResponse(
            case=saved,
            extraction=extraction,
            voice_summary_text=voice_txt,
        )

    def list_case_extractions(
        self,
        *,
        case_id: str,
        principal: AuthPrincipal,
    ) -> list[DocumentExtractionRecord]:
        aggregate = self._case_repo.get_case(case_id, principal=principal)
        self._case_service._enforce_case_access(aggregate, principal, write=False)
        return list(aggregate.document_extractions)

    async def resolve_document_extraction(
        self,
        *,
        case_id: str,
        extraction_id: str,
        principal: AuthPrincipal,
        req: ResolveExtractionRequest,
    ) -> DocumentExtractionActionResponse:
        """Apply confirmed doc facts or preserve speech-vs-doc conflict & run PathDelta."""
        aggregate = self._case_repo.get_case(case_id, principal=principal)
        self._case_service._enforce_case_access(aggregate, principal, write=True)

        replayed, scoped_key, payload_hash = DeterministicCaseService._check_idempotency(
            aggregate,
            scope="resolve_doc_extraction",
            idempotency_key=req.idempotency_key,
            payload={
                "extraction_id": extraction_id,
                "action": req.action,
                "accepted_field_keys": sorted(req.accepted_field_keys),
                "override_conflicting_fields": req.override_conflicting_fields,
            },
        )
        ext = next(
            (e for e in aggregate.document_extractions if e.extraction_id == extraction_id),
            None,
        )
        if ext is None:
            raise NotFoundDomainError(
                f"Extraction '{extraction_id}' was not found on case '{case_id}'."
            )
        if replayed:
            return DocumentExtractionActionResponse(case=aggregate, extraction=ext)
        if aggregate.case_revision != req.expected_revision:
            raise RevisionConflictError(req.expected_revision, aggregate.case_revision)

        doc = next(
            (
                d
                for d in aggregate.documents
                if d.document_id == ext.document_id and d.case_id == case_id
            ),
            None,
        )
        manifest = self._case_service._active_manifest()
        target_lang = req.language_code or aggregate.preferred_language

        # Ensure documentary EvidenceSubmissionRecord uses owned document ID cleanly
        existing_ev = next(
            (ev for ev in aggregate.evidence_items if ev.evidence_id == ext.document_id),
            None,
        )
        ev_status = (
            "verified"
            if req.action == "accept_document_facts"
            else ("conflicting" if req.action == "flag_conflict" else "rejected")
        )
        if req.action in {"accept_document_facts", "flag_conflict"} and doc is None:
            raise DomainValidationError(
                f"Extraction document '{ext.document_id}' does not belong to case '{case_id}'.",
                code="cross_case_or_missing_document_reference",
            )
        if req.action == "accept_document_facts":
            if ext.case_id != case_id or doc is None or ext.document_type != doc.document_type:
                raise DomainValidationError("Document and extraction do not match this case.")
            available = {
                field.field_id for field in ext.extracted_fields
                if field.document_id == doc.document_id and field.normalized_value is not None
            }
            selected_keys = set(req.accepted_field_keys) or available
            required = set(REQUIRED_FIELDS_BY_DOC_TYPE.get(doc.document_type, ()))
            if (
                not selected_keys
                or not selected_keys.issubset(available)
                or not required.issubset(selected_keys)
                or ext.quality.missing_required_fields
            ):
                raise DomainValidationError(
                    "Confirm the required fields from a complete supporting document.",
                    code="incomplete_document_evidence",
                )
        if existing_ev is not None:
            if (
                existing_ev.storage_document_id is not None
                and doc is not None
                and existing_ev.storage_document_id != doc.document_id
            ):
                raise DomainValidationError(
                    f"Evidence record '{existing_ev.evidence_id}' links to mismatched document.",
                    code="cross_case_or_missing_document_reference",
                )
            existing_ev.status = ev_status
            if not existing_ev.storage_document_id and doc is not None:
                existing_ev.storage_document_id = doc.document_id
        else:
            aggregate.evidence_items.append(
                EvidenceSubmissionRecord(
                    evidence_id=ext.document_id,
                    case_id=case_id,
                    evidence_type=ext.document_type,
                    title=doc.original_filename if doc else ext.document_type,
                    status=ev_status,
                    storage_document_id=doc.document_id if doc else None,
                )
            )

        selected = set(req.accepted_field_keys)
        discrepancy_keys = {d.field_key for d in ext.discrepancies}
        changed_any_fact = False

        if req.action == "accept_document_facts":
            ext.reviewed_status = "accepted"
            ext.reviewed_by = principal.user_id
            if req.resolution_notes:
                ext.confidence_notes = req.resolution_notes
            if doc:
                doc.intake_status = "accepted"
            for ef in ext.extracted_fields:
                if selected and ef.field_id not in selected:
                    continue
                schema = manifest.fact_schemas.get(ef.field_id)
                if schema is None:
                    continue
                is_conflict_field = ef.field_id in discrepancy_keys
                # Preserve conflict cleanly unless user explicitly overrides conflict resolution
                updated_rec, _, _ = BusinessContextManager.apply_fact_update(
                    case_id=case_id,
                    existing_facts=aggregate.facts,
                    schema=schema,
                    update=FactUpdateInput(
                        fact_key=ef.field_id,
                        value=ef.normalized_value,
                        source_evidence_ref=f"doc:{ext.document_id}",
                        source_type="document",
                        confirmation_status=ConfirmationStatus.CONFIRMED,
                        verification_status=FactVerificationStatus.EVIDENCE_SUPPORTED,
                        correction_reason=(
                            req.resolution_notes
                            or f"Confirmed from uploaded {ext.document_type} page {ef.page_number}"
                        ),
                    ),
                    record_as_conflict_if_different=(
                        is_conflict_field and not req.override_conflicting_fields
                    ),
                    resolved_source_document_id=doc.document_id if doc else None,
                )
                aggregate.facts[schema.fact_key] = updated_rec
                changed_any_fact = True

        elif req.action == "flag_conflict":
            ext.reviewed_status = "conflicting"
            ext.reviewed_by = principal.user_id
            if req.resolution_notes:
                ext.confidence_notes = req.resolution_notes
            if doc:
                doc.intake_status = "conflict_detected"
            for d in ext.discrepancies:
                schema = manifest.fact_schemas.get(d.field_key)
                if schema is None:
                    continue
                updated_rec, _, _ = BusinessContextManager.apply_fact_update(
                    case_id=case_id,
                    existing_facts=aggregate.facts,
                    schema=schema,
                    update=FactUpdateInput(
                        fact_key=d.field_key,
                        value=d.document_value,
                        source_evidence_ref=f"doc:{ext.document_id}",
                        source_type="document",
                        confirmation_status=ConfirmationStatus.CONFIRMED,
                        verification_status=FactVerificationStatus.EVIDENCE_SUPPORTED,
                        correction_reason=req.resolution_notes or d.description,
                    ),
                    record_as_conflict_if_different=True,
                    resolved_source_document_id=doc.document_id if doc else None,
                )
                aggregate.facts[schema.fact_key] = updated_rec
                changed_any_fact = True

        else:
            ext.reviewed_status = "rejected"
            ext.reviewed_by = principal.user_id
            if req.resolution_notes:
                ext.confidence_notes = req.resolution_notes
            if doc:
                doc.intake_status = "rejected"

        aggregate.case_revision += 1
        if req.idempotency_key and scoped_key and payload_hash:
            aggregate.idempotency_keys_seen.append(req.idempotency_key)
            aggregate.idempotency_payloads[scoped_key] = payload_hash

        aggregate.audit_logs.append(
            AuditEventRecord(
                case_id=case_id,
                actor_user_id=principal.user_id,
                actor_role=principal.role.value,
                event_type="document_resolution",
                action=req.action,
                case_revision=aggregate.case_revision,
                detail={
                    "extraction_id": extraction_id,
                    "document_id": ext.document_id,
                    "changed_any_fact": changed_any_fact,
                    "override_conflicts": req.override_conflicting_fields,
                },
            )
        )

        self._case_service._run_evaluation_pass(
            aggregate,
            principal=principal,
            trigger_reason=f"document_resolution:{req.action}",
            trigger_fact_key=None,
            changed_evidence_type=None,
        )
        saved = self._case_repo.save_case_with_revision_check(
            aggregate,
            expected_revision=req.expected_revision,
            principal=principal,
        )

        if ext.discrepancies and req.action == "flag_conflict":
            voice_txt = build_discrepancy_voice_summary(
                discrepancies=ext.discrepancies,
                language_code=target_lang,
            )
        else:
            voice_txt = (
                f"[{saved.journey_id}] Document {ext.document_type} review ({req.action}) "
                f"updated case revision {saved.case_revision}. Pathway: "
                f"{saved.evaluated_pathway or 'unresolved'}."
            )
        audio_b64, audio_mime, tts_err = await self._maybe_speak(
            voice_txt, target_lang, req.synthesize_reply
        )
        return DocumentExtractionActionResponse(
            case=saved,
            extraction=ext,
            voice_summary_text=voice_txt,
            audio_base64=audio_b64,
            audio_mime_type=audio_mime,
            tts_error=tts_err,
        )

    async def _maybe_speak(
        self,
        text: str,
        language_code: str,
        enabled: bool,
    ) -> tuple[str | None, str | None, str | None]:
        if not enabled or not text.strip():
            return None, None, None
        if not self._speech._settings.is_sarvam_configured:
            return None, None, "Sarvam speech provider not configured for audio playback."
        try:
            tts = await self._speech.synthesize(text=text[:480], language_code=language_code)
            return base64.b64encode(tts.audio_bytes).decode("ascii"), tts.mime_type, None
        except Exception as exc:
            return None, None, getattr(exc, "message", str(exc))
