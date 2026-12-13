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
)
from app.modules.authority_bridge import EscalationSummary
from app.modules.business_context import BusinessFactRecord
from app.modules.evidence_graph import EvidenceGraphSnapshot
from app.modules.minimum_question import QuestionPlanResult
from app.modules.path_delta import (
    EvaluationSnapshot,
    EvidenceSubmissionRecord,
    PathDeltaSummary,
)
from app.modules.readiness_pack import StructuredDecisionPack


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
    latest_evaluation: EvaluationSnapshot | None = None
    evaluation_history: list[EvaluationSnapshot] = Field(default_factory=list)
    delta_history: list[PathDeltaSummary] = Field(default_factory=list)
    latest_question_plan: QuestionPlanResult | None = None
    latest_evidence_graph: EvidenceGraphSnapshot | None = None
    packs: list[StructuredDecisionPack] = Field(default_factory=list)
    escalations: list[EscalationSummary] = Field(default_factory=list)
    audit_logs: list[AuditEventRecord] = Field(default_factory=list)
    idempotency_keys_seen: list[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class CaseRepository(Protocol):
    """Persistence contract separating domain logic from Supabase or dev storage."""

    def create_case(self, aggregate: BusinessCaseAggregate) -> BusinessCaseAggregate:
        """Persist a new business case."""
        ...

    def get_case(self, case_id: str) -> BusinessCaseAggregate:
        """Retrieve case aggregate or raise NotFoundDomainError."""
        ...

    def list_cases_for_owner(self, owner_user_id: str) -> list[BusinessCaseAggregate]:
        """List cases owned by caller."""
        ...

    def list_all_cases(self) -> list[BusinessCaseAggregate]:
        """List all cases (for authorized reviewer/admin inspection)."""
        ...

    def save_case_with_revision_check(
        self,
        aggregate: BusinessCaseAggregate,
        *,
        expected_revision: int,
    ) -> BusinessCaseAggregate:
        """Atomically persist updated aggregate if expected_revision matches current."""
        ...


class InMemoryDevCaseRepository:
    """Explicitly labeled development/test in-memory repository (never used in production)."""

    def __init__(self) -> None:
        self._cases: dict[str, BusinessCaseAggregate] = {}

    def create_case(self, aggregate: BusinessCaseAggregate) -> BusinessCaseAggregate:
        stored = aggregate.model_copy(deep=True)
        self._cases[stored.case_id] = stored
        return stored.model_copy(deep=True)

    def get_case(self, case_id: str) -> BusinessCaseAggregate:
        found = self._cases.get(case_id)
        if found is None:
            raise NotFoundDomainError(f"Case '{case_id}' was not found.")
        return found.model_copy(deep=True)

    def list_cases_for_owner(self, owner_user_id: str) -> list[BusinessCaseAggregate]:
        return [
            c.model_copy(deep=True)
            for c in self._cases.values()
            if c.owner_user_id == owner_user_id
        ]

    def list_all_cases(self) -> list[BusinessCaseAggregate]:
        return [c.model_copy(deep=True) for c in self._cases.values()]

    def save_case_with_revision_check(
        self,
        aggregate: BusinessCaseAggregate,
        *,
        expected_revision: int,
    ) -> BusinessCaseAggregate:
        current = self._cases.get(aggregate.case_id)
        if current is None:
            raise NotFoundDomainError(f"Case '{aggregate.case_id}' was not found.")
        if current.case_revision != expected_revision:
            raise RevisionConflictError(expected_revision, current.case_revision)

        stored = aggregate.model_copy(deep=True)
        stored.updated_at = datetime.now(UTC)
        self._cases[stored.case_id] = stored
        return stored.model_copy(deep=True)


_DEV_MEMORY_REPO = InMemoryDevCaseRepository()


def get_case_repository(settings: Settings) -> CaseRepository:
    """Resolve active repository; production fails closed if Supabase is unconfigured."""
    if settings.is_supabase_configured:
        # Live Supabase PostgreSQL persistence activates when live SQL adapter is wired;
        # avoid silently pretending writes hit remote DB.
        raise ProviderUnconfiguredError(
            "supabase-case-repository",
            "SUPABASE_URL (live PostgreSQL persistence adapter activates in Phase 4/5 "
            "or dev memory mode)",
        )
    if settings.is_dev_memory_repository_active:
        return _DEV_MEMORY_REPO
    if settings.is_production_like:
        raise EnvironmentIsolationError(
            "Production/staging mode requires configured database persistence and refuses "
            "in-memory storage."
        )
    raise ProviderUnconfiguredError(
        "persistence",
        "SUPABASE_URL (or DEV_REPOSITORY_MODE=memory in development)",
    )


def reset_dev_memory_repository() -> None:
    """Clear dev in-memory store strictly for test isolation."""
    _DEV_MEMORY_REPO._cases.clear()
