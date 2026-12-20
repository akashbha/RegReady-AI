"""Case persistence repository contracts and explicit dev-only in-memory implementation."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, Protocol

from pydantic import BaseModel, Field

from app.core.config import Settings
from app.core.exceptions import (
    EnvironmentIsolationError,
    NotFoundDomainError,
    ProviderUnconfiguredError,
    RevisionConflictError,
    UnauthorizedActionError,
)
from app.core.security import AuthPrincipal, UserRole
from app.modules.authority_bridge import EscalationSummary, EscalationTriggerReason
from app.modules.business_context import BusinessFactRecord
from app.modules.doc_intel import DocumentExtractionRecord
from app.modules.evaluation_harness import EvaluationRunRecord
from app.modules.evidence_graph import EvidenceGraphSnapshot
from app.modules.minimum_question import QuestionPlanResult
from app.modules.path_delta import (
    EvaluationSnapshot,
    EvidenceSubmissionRecord,
    PathDeltaSummary,
)
from app.modules.readiness_pack import StructuredDecisionPack
from app.modules.vaani_engine import SpeechEvidenceRecord
from app.modules.vaani_engine.extraction import CandidateFactRecord


class CaseDocumentRecord(BaseModel):
    """Persisted private storage metadata for a case-scoped uploaded document."""

    document_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    case_id: str
    uploaded_by: str
    document_type: str
    original_filename: str
    mime_type: str
    file_size_bytes: int = Field(gt=0)
    storage_bucket: str
    storage_object_path: str
    sha256_hash: str
    intake_status: str = "uploaded"
    rejection_reason: str | None = None
    page_count: int | None = None
    image_width: int | None = None
    image_height: int | None = None
    is_scanned: bool | None = None
    ocr_backend: str | None = None
    quality_warnings: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class VoiceProcessingMetric(BaseModel):
    """Observed per-turn processing telemetry without fabricated confidence or cost."""

    metric_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    turn_id: str
    channel: str
    stt_status: str = "not_run"
    llm_status: str = "not_run"
    tts_status: str = "not_run"
    stt_latency_ms: float | None = None
    llm_latency_ms: float | None = None
    confirmation_latency_ms: float | None = None
    db_latency_ms: float | None = None
    rule_latency_ms: float | None = None
    tts_latency_ms: float | None = None
    end_to_end_latency_ms: float | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    provider_retry_count: int = 0
    stt_model: str | None = None
    llm_model: str | None = None
    tts_model: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class AuditEventRecord(BaseModel):
    """Append-only audit trail entry."""

    audit_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    case_id: str
    actor_user_id: str
    actor_role: str
    event_type: str
    action: str
    case_revision: int
    detail: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class BusinessCaseAggregate(BaseModel):
    """Complete deterministic state aggregate for one fictional/synthetic MSME case."""

    case_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    case_code: str
    owner_user_id: str
    business_name: str
    journey_id: str
    journey_version: str
    is_synthetic: bool = True
    preferred_language: str = "en-IN"
    case_revision: int = 0
    status: str = "active"
    evaluated_pathway: str | None = None
    facts: dict[str, BusinessFactRecord] = Field(default_factory=dict)
    evidence_items: list[EvidenceSubmissionRecord] = Field(default_factory=list)
    documents: list[CaseDocumentRecord] = Field(default_factory=list)
    document_extractions: list[DocumentExtractionRecord] = Field(default_factory=list)
    latest_evaluation: EvaluationSnapshot | None = None
    evaluation_history: list[EvaluationSnapshot] = Field(default_factory=list)
    delta_history: list[PathDeltaSummary] = Field(default_factory=list)
    latest_question_plan: QuestionPlanResult | None = None
    latest_evidence_graph: EvidenceGraphSnapshot | None = None
    packs: list[StructuredDecisionPack] = Field(default_factory=list)
    escalations: list[EscalationSummary] = Field(default_factory=list)
    audit_logs: list[AuditEventRecord] = Field(default_factory=list)
    conversation_turns: list[SpeechEvidenceRecord] = Field(default_factory=list)
    pending_candidates: list[CandidateFactRecord] = Field(default_factory=list)
    processing_metrics: list[VoiceProcessingMetric] = Field(default_factory=list)
    idempotency_keys_seen: list[str] = Field(default_factory=list)
    idempotency_payloads: dict[str, str] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ReviewerQueueItem(BaseModel):
    """Sanitized escalation item returned to authorized reviewer / admin workspace."""

    escalation_id: str
    case_id: str
    case_code: str
    business_name: str
    journey_id: str
    preferred_language: str
    case_status: str
    case_revision: int
    evaluated_pathway: str | None = None
    trigger_reason: EscalationTriggerReason
    summary: str
    unresolved_items: list[str] = Field(default_factory=list)
    status: str
    assigned_reviewer_id: str | None = None
    reviewer_notes: str | None = None
    requested_questions: list[str] = Field(default_factory=list)
    clarification_response: str | None = None
    resolved_by: str | None = None
    resolved_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class CaseRepository(Protocol):
    """Persistence contract separating domain logic from Supabase or dev storage."""

    def create_case(
        self,
        aggregate: BusinessCaseAggregate,
        *,
        principal: AuthPrincipal | None = None,
    ) -> BusinessCaseAggregate:
        """Persist a new business case."""
        ...

    def get_case(
        self,
        case_id: str,
        *,
        principal: AuthPrincipal | None = None,
    ) -> BusinessCaseAggregate:
        """Retrieve case aggregate or raise NotFoundDomainError."""
        ...

    def list_cases_for_owner(
        self,
        owner_user_id: str,
        *,
        principal: AuthPrincipal | None = None,
    ) -> list[BusinessCaseAggregate]:
        """List cases owned by caller."""
        ...

    def list_all_cases(
        self,
        *,
        principal: AuthPrincipal | None = None,
    ) -> list[BusinessCaseAggregate]:
        """List all cases (for authorized reviewer/admin inspection)."""
        ...

    def save_case_with_revision_check(
        self,
        aggregate: BusinessCaseAggregate,
        *,
        expected_revision: int,
        principal: AuthPrincipal | None = None,
    ) -> BusinessCaseAggregate:
        """Atomically persist updated aggregate if expected_revision matches current."""
        ...

    def list_reviewer_queue(
        self,
        *,
        principal: AuthPrincipal,
        status: str | None = None,
        trigger_reason: str | None = None,
        search: str | None = None,
    ) -> list[ReviewerQueueItem]:
        """List escalations strictly within caller's RBAC/RLS scope."""
        ...

    def save_evaluation_run(
        self,
        run: EvaluationRunRecord,
        *,
        principal: AuthPrincipal,
    ) -> EvaluationRunRecord:
        """Persist an immutable Phase 7 evaluation run and its case outcomes."""
        ...

    def list_evaluation_runs(
        self,
        *,
        principal: AuthPrincipal,
        limit: int = 25,
    ) -> list[EvaluationRunRecord]:
        """List persisted evaluation runs strictly for authorized reviewer/admin roles."""
        ...

    def get_evaluation_run(
        self,
        run_id: str,
        *,
        principal: AuthPrincipal,
    ) -> EvaluationRunRecord:
        """Fetch one persisted evaluation run including per-case results."""
        ...


class InMemoryDevCaseRepository:
    """Explicitly labeled development/test in-memory repository (never used in production)."""

    def __init__(self) -> None:
        self._cases: dict[str, BusinessCaseAggregate] = {}
        self._evaluation_runs: dict[str, EvaluationRunRecord] = {}

    def create_case(
        self,
        aggregate: BusinessCaseAggregate,
        *,
        principal: AuthPrincipal | None = None,
    ) -> BusinessCaseAggregate:
        _ = principal
        stored = aggregate.model_copy(deep=True)
        self._cases[stored.case_id] = stored
        return stored.model_copy(deep=True)

    def get_case(
        self,
        case_id: str,
        *,
        principal: AuthPrincipal | None = None,
    ) -> BusinessCaseAggregate:
        _ = principal
        found = self._cases.get(case_id)
        if found is None:
            raise NotFoundDomainError(f"Case '{case_id}' was not found.")
        return found.model_copy(deep=True)

    def list_cases_for_owner(
        self,
        owner_user_id: str,
        *,
        principal: AuthPrincipal | None = None,
    ) -> list[BusinessCaseAggregate]:
        _ = principal
        return [
            c.model_copy(deep=True)
            for c in self._cases.values()
            if c.owner_user_id == owner_user_id
        ]

    def list_all_cases(
        self,
        *,
        principal: AuthPrincipal | None = None,
    ) -> list[BusinessCaseAggregate]:
        _ = principal
        return [c.model_copy(deep=True) for c in self._cases.values()]

    def save_case_with_revision_check(
        self,
        aggregate: BusinessCaseAggregate,
        *,
        expected_revision: int,
        principal: AuthPrincipal | None = None,
    ) -> BusinessCaseAggregate:
        _ = principal
        current = self._cases.get(aggregate.case_id)
        if current is None:
            raise NotFoundDomainError(f"Case '{aggregate.case_id}' was not found.")
        if current.case_revision != expected_revision:
            raise RevisionConflictError(expected_revision, current.case_revision)

        stored = aggregate.model_copy(deep=True)
        stored.updated_at = datetime.now(UTC)
        self._cases[stored.case_id] = stored
        return stored.model_copy(deep=True)

    def list_reviewer_queue(
        self,
        *,
        principal: AuthPrincipal,
        status: str | None = None,
        trigger_reason: str | None = None,
        search: str | None = None,
    ) -> list[ReviewerQueueItem]:
        if principal.role not in {UserRole.REVIEWER, UserRole.ADMIN}:
            raise UnauthorizedActionError(
                "Only reviewers and administrators may access the escalation queue."
            )
        q_norm = search.strip().lower() if search and search.strip() else None
        items: list[ReviewerQueueItem] = []
        for c in self._cases.values():
            for esc in c.escalations:
                if (
                    principal.role == UserRole.REVIEWER
                    and esc.assigned_reviewer_id != principal.user_id
                ):
                    continue
                if status and esc.status != status:
                    continue
                if trigger_reason and esc.trigger_reason.value != trigger_reason:
                    continue
                if q_norm and not (
                    q_norm in c.case_code.lower()
                    or q_norm in c.business_name.lower()
                    or q_norm in esc.summary.lower()
                ):
                    continue
                items.append(
                    ReviewerQueueItem(
                        escalation_id=esc.escalation_id,
                        case_id=c.case_id,
                        case_code=c.case_code,
                        business_name=c.business_name,
                        journey_id=c.journey_id,
                        preferred_language=c.preferred_language,
                        case_status=c.status,
                        case_revision=c.case_revision,
                        evaluated_pathway=c.evaluated_pathway,
                        trigger_reason=esc.trigger_reason,
                        summary=esc.summary,
                        unresolved_items=list(esc.unresolved_items),
                        status=esc.status,
                        assigned_reviewer_id=esc.assigned_reviewer_id,
                        reviewer_notes=esc.reviewer_notes,
                        requested_questions=list(esc.requested_questions),
                        clarification_response=esc.clarification_response,
                        resolved_by=esc.resolved_by,
                        resolved_at=esc.resolved_at,
                        created_at=esc.created_at,
                        updated_at=esc.updated_at,
                    )
                )
        items.sort(key=lambda i: i.updated_at, reverse=True)
        return items

    def save_evaluation_run(
        self,
        run: EvaluationRunRecord,
        *,
        principal: AuthPrincipal,
    ) -> EvaluationRunRecord:
        if principal.role != UserRole.ADMIN:
            raise UnauthorizedActionError("Only administrators may record evaluation runs.")
        if run.run_id in self._evaluation_runs:
            raise RevisionConflictError(0, 1)
        stored = run.model_copy(deep=True)
        self._evaluation_runs[stored.run_id] = stored
        return stored.model_copy(deep=True)

    def list_evaluation_runs(
        self,
        *,
        principal: AuthPrincipal,
        limit: int = 25,
    ) -> list[EvaluationRunRecord]:
        if principal.role not in {UserRole.REVIEWER, UserRole.ADMIN}:
            raise UnauthorizedActionError(
                "Only reviewers and administrators may view evaluation runs."
            )
        runs = sorted(
            self._evaluation_runs.values(),
            key=lambda r: r.started_at,
            reverse=True,
        )
        return [r.model_copy(deep=True) for r in runs[: max(1, limit)]]

    def get_evaluation_run(
        self,
        run_id: str,
        *,
        principal: AuthPrincipal,
    ) -> EvaluationRunRecord:
        if principal.role not in {UserRole.REVIEWER, UserRole.ADMIN}:
            raise UnauthorizedActionError(
                "Only reviewers and administrators may inspect evaluation runs."
            )
        found = self._evaluation_runs.get(run_id)
        if found is None:
            raise NotFoundDomainError(f"Evaluation run '{run_id}' was not found.")
        return found.model_copy(deep=True)


_DEV_MEMORY_REPO = InMemoryDevCaseRepository()


def get_case_repository(settings: Settings) -> CaseRepository:
    """Resolve active repository; never falls back silently to memory if DB configured."""
    if settings.is_supabase_configured or (
        settings.app_database_url and settings.app_database_url.get_secret_value().strip()
    ):
        from app.repositories.postgres_repo import PostgresCaseRepository

        has_app_db = bool(
            settings.app_database_url and settings.app_database_url.get_secret_value().strip()
        )
        if not has_app_db:
            raise ProviderUnconfiguredError(
                "database-runtime",
                "APP_DATABASE_URL (restricted non-postgres runtime credential required)",
            )
        return PostgresCaseRepository(settings)
    if settings.is_dev_memory_repository_active:
        return _DEV_MEMORY_REPO
    if settings.is_production_like:
        raise EnvironmentIsolationError(
            "Production/staging mode requires configured database persistence and refuses "
            "in-memory storage."
        )
    raise ProviderUnconfiguredError(
        "persistence",
        "SUPABASE_URL + APP_DATABASE_URL (or DEV_REPOSITORY_MODE=memory in development)",
    )


def reset_dev_memory_repository() -> None:
    """Clear dev in-memory store strictly for test isolation."""
    _DEV_MEMORY_REPO._cases.clear()
    _DEV_MEMORY_REPO._evaluation_runs.clear()
    from app.orchestration.checkpointer import reset_dev_memory_checkpoints

    reset_dev_memory_checkpoints()
