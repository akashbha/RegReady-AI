"""SourceVault: versioned regulatory source governance, permissions, and rule impact."""

from __future__ import annotations

import hashlib
import re
import uuid
from datetime import UTC, date, datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from app.core.exceptions import (
    DomainValidationError,
    EnvironmentIsolationError,
    UnauthorizedActionError,
)
from app.core.security import AuthPrincipal, UserRole
from app.modules.rules_engine.evaluator import RuleManifest

_SHA256_RE = re.compile(r"^[a-f0-9]{64}$")


class SourceReviewStatus(StrEnum):
    """Strict SourceVault approval lifecycle states."""

    DRAFT = "draft"
    REVIEWED = "reviewed"
    ACTIVE = "active"
    SUPERSEDED = "superseded"
    REJECTED = "rejected"


class PermittedUseClass(StrEnum):
    """Separates runtime regulatory decisions from external research and synthetic fixtures."""

    RUNTIME_DECISION = "runtime_decision"
    EXTERNAL_RESEARCH_NON_RUNTIME = "external_research_non_runtime"
    SYNTHETIC_DEV = "synthetic_dev"


class SourceEnvironmentClass(StrEnum):
    """Isolates synthetic fixtures from official production regulatory journeys."""

    SYNTHETIC_DEV = "synthetic_dev"
    OFFICIAL_PROD = "official_prod"


class ClauseType(StrEnum):
    """Structural legal/regulatory clause taxonomy."""

    SECTION = "section"
    DEFINITION = "definition"
    CONDITION = "condition"
    EXCEPTION = "exception"
    TABLE = "table"
    CROSS_REFERENCE = "cross_reference"
    FOOTNOTE = "footnote"


class RegulatorySourceRecord(BaseModel):
    """Complete governance metadata record for a permitted official or synthetic source."""

    source_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    source_code: str = Field(min_length=2, max_length=120)
    title: str = Field(min_length=2, max_length=300)
    issuing_authority: str = Field(min_length=2, max_length=200)
    official_url: str | None = None
    document_type: str = Field(default="regulatory_guideline", min_length=2, max_length=100)
    jurisdiction: str = Field(default="India", min_length=2, max_length=100)
    publication_date: date | None = None
    effective_date: date | None = None
    retrieval_date: datetime = Field(default_factory=lambda: datetime.now(UTC))
    version_label: str = Field(min_length=1, max_length=50)
    checksum_sha256: str = Field(pattern="^[a-f0-9]{64}$")
    language: str = Field(default="en-IN", min_length=2, max_length=20)
    permitted_use: PermittedUseClass = PermittedUseClass.SYNTHETIC_DEV
    review_status: SourceReviewStatus = SourceReviewStatus.DRAFT
    journey_code: str = Field(default="SYNTHETIC-MSME-REG-2026", min_length=2, max_length=100)
    environment_classification: SourceEnvironmentClass = SourceEnvironmentClass.SYNTHETIC_DEV
    is_synthetic: bool = True
    superseded_source_id: str | None = None
    ingestion_status: str = "ingested"
    created_by: str
    reviewed_by: str | None = None
    activated_by: str | None = None
    activated_at: datetime | None = None
    review_notes: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class SourceClauseChunk(BaseModel):
    """Clause-aware parsed passage with provenance, hash, and verified embedding metadata."""

    clause_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    source_id: str
    source_code: str
    source_version: str
    clause_ref: str
    parent_clause_ref: str | None = None
    section_title: str = ""
    clause_type: ClauseType = ClauseType.SECTION
    page_number: int = Field(ge=1)
    clause_text: str = Field(min_length=1)
    clause_hash: str = Field(pattern="^[a-f0-9]{64}$")
    preserved_tables: list[str] = Field(default_factory=list)
    cross_references: list[str] = Field(default_factory=list)
    metadata_json: dict[str, object] = Field(default_factory=dict)
    embedding: list[float] | None = None
    embedding_model: str | None = None
    embedding_version: str | None = None
    embedding_dimension: int | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class SourceUpdateImpactReport(BaseModel):
    """Impact analysis generated when a regulatory source is superseded or deactivated."""

    source_id: str
    source_code: str
    new_version_label: str
    affected_clause_refs: list[str] = Field(default_factory=list)
    impacted_rule_ids: list[str] = Field(default_factory=list)
    impacted_case_ids: list[str] = Field(default_factory=list)
    rules_marked_for_review: bool = False
    audit_note: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


def compute_sha256_hex(content: bytes) -> str:
    """Return lowercase 64-char SHA-256 hex digest."""
    return hashlib.sha256(content).hexdigest()


class SourceVaultManager:
    """Enforces SourceVault registration, environment isolation, activation, and updates."""

    @staticmethod
    def validate_source_environment_boundaries(source: RegulatorySourceRecord) -> None:
        """Prevent synthetic/official and external-research boundary violations."""
        if source.is_synthetic:
            if source.environment_classification != SourceEnvironmentClass.SYNTHETIC_DEV:
                raise EnvironmentIsolationError(
                    "Synthetic source must carry environment_classification='synthetic_dev'."
                )
            if source.permitted_use != PermittedUseClass.SYNTHETIC_DEV:
                raise EnvironmentIsolationError(
                    "Synthetic source cannot be marked as runtime official decision material."
                )
            if not source.journey_code.startswith("SYNTHETIC-"):
                raise EnvironmentIsolationError(
                    "Synthetic sources cannot bind to non-synthetic official journey codes."
                )
        else:
            if source.environment_classification == SourceEnvironmentClass.SYNTHETIC_DEV:
                raise EnvironmentIsolationError(
                    "Official source must not be tagged environment_classification='synthetic_dev'."
                )
            if source.permitted_use == PermittedUseClass.SYNTHETIC_DEV:
                raise EnvironmentIsolationError(
                    "Official source must specify runtime_decision or "
                    "external_research_non_runtime."
                )

    @staticmethod
    def require_reviewer_or_admin(principal: AuthPrincipal, action: str) -> None:
        if principal.role not in {UserRole.REVIEWER, UserRole.ADMIN}:
            raise UnauthorizedActionError(
                f"Only reviewers or administrators may {action}; applicants are denied."
            )

    @classmethod
    def check_duplicate_source(
        cls,
        *,
        existing_sources: list[RegulatorySourceRecord],
        source_code: str,
        version_label: str,
        checksum_sha256: str,
        journey_code: str,
    ) -> None:
        """Reject duplicate content hashes or duplicate (source_code, version_label)."""
        for existing in existing_sources:
            if existing.source_code == source_code and existing.version_label == version_label:
                raise DomainValidationError(
                    f"Source '{source_code}' version '{version_label}' already exists.",
                    code="duplicate_source_version",
                )
            if (
                existing.checksum_sha256 == checksum_sha256
                and existing.journey_code == journey_code
                and existing.review_status != SourceReviewStatus.REJECTED
            ):
                raise DomainValidationError(
                    f"Duplicate source content hash matches existing source "
                    f"'{existing.source_code}' ({existing.version_label}).",
                    code="duplicate_source_content",
                )

    @staticmethod
    def validate_chunk_embedding_provenance(chunk: SourceClauseChunk) -> None:
        """Reject embedded clauses missing model, version, dimension=1536, or content hash."""
        if chunk.embedding is None:
            return
        if len(chunk.embedding) != 1536 or chunk.embedding_dimension != 1536:
            raise DomainValidationError(
                f"Clause '{chunk.clause_ref}' requires exact 1536-dim embedding provenance.",
                code="invalid_embedding_provenance",
            )
        if not chunk.embedding_model or not chunk.embedding_model.strip():
            raise DomainValidationError(
                f"Clause '{chunk.clause_ref}' embedding is missing embedding_model.",
                code="missing_embedding_model",
            )
        if not chunk.embedding_version or not chunk.embedding_version.strip():
            raise DomainValidationError(
                f"Clause '{chunk.clause_ref}' embedding is missing embedding_version.",
                code="missing_embedding_version",
            )
        if not chunk.clause_hash or not _SHA256_RE.fullmatch(chunk.clause_hash):
            raise DomainValidationError(
                f"Clause '{chunk.clause_ref}' is missing a valid 64-hex SHA-256 content_hash.",
                code="invalid_content_hash",
            )

    @staticmethod
    def validate_supersession(
        *,
        new_source: RegulatorySourceRecord,
        old_source: RegulatorySourceRecord,
        existing_sources: list[RegulatorySourceRecord],
    ) -> None:
        """Enforce same-journey, same-environment, non-self, acyclic supersession."""
        if new_source.source_id == old_source.source_id:
            raise DomainValidationError(
                "Self-referencing regulatory source supersession is forbidden.",
                code="self_supersession_forbidden",
            )
        if old_source.review_status in {SourceReviewStatus.DRAFT, SourceReviewStatus.REJECTED}:
            raise DomainValidationError(
                f"Source in '{old_source.review_status.value}' status cannot be superseded.",
                code="invalid_supersession_target_state",
            )
        if old_source.review_status == SourceReviewStatus.SUPERSEDED:
            raise DomainValidationError(
                "Source has already been superseded.",
                code="already_superseded",
            )
        if (
            new_source.environment_classification != old_source.environment_classification
            or new_source.is_synthetic != old_source.is_synthetic
            or new_source.journey_code != old_source.journey_code
        ):
            raise EnvironmentIsolationError(
                "Cross-environment or cross-journey source supersession is forbidden."
            )

        by_id = {s.source_id: s for s in existing_sources}
        by_id[new_source.source_id] = new_source
        visited: set[str] = {new_source.source_id}
        cursor: str | None = old_source.source_id
        for _ in range(128):
            if cursor is None:
                break
            if cursor in visited:
                raise DomainValidationError(
                    "Cyclic regulatory source supersession chain is forbidden.",
                    code="cyclic_supersession_forbidden",
                )
            visited.add(cursor)
            node = by_id.get(cursor)
            cursor = node.superseded_source_id if node is not None else None

    @classmethod
    def review_source(
        cls,
        *,
        source: RegulatorySourceRecord,
        principal: AuthPrincipal,
        approve: bool,
        review_notes: str | None = None,
    ) -> RegulatorySourceRecord:
        """Transition a draft source to 'reviewed' or 'rejected' (reviewer/admin only)."""
        cls.require_reviewer_or_admin(principal, "review regulatory sources")
        if source.review_status == SourceReviewStatus.SUPERSEDED:
            raise DomainValidationError(
                "Superseded sources cannot be re-reviewed or reactivated.",
                code="superseded_source_immutable",
            )
        if source.review_status != SourceReviewStatus.DRAFT:
            raise DomainValidationError(
                f"Only draft sources can be reviewed (current='{source.review_status.value}').",
                code="invalid_source_review_state",
            )
        next_status = SourceReviewStatus.REVIEWED if approve else SourceReviewStatus.REJECTED
        return source.model_copy(
            update={
                "review_status": next_status,
                "reviewed_by": principal.user_id,
                "review_notes": review_notes,
            }
        )

    @classmethod
    def activate_source(
        cls,
        *,
        source: RegulatorySourceRecord,
        principal: AuthPrincipal,
        organizer_journey_confirmed: bool,
    ) -> RegulatorySourceRecord:
        """Activate a reviewed source after enforcing synthetic & permitted-use guards."""
        cls.require_reviewer_or_admin(principal, "activate regulatory sources")
        cls.validate_source_environment_boundaries(source)

        if organizer_journey_confirmed and source.is_synthetic:
            raise EnvironmentIsolationError(
                "Synthetic sources are strictly forbidden when organizer_journey_confirmed=true."
            )
        if source.permitted_use == PermittedUseClass.EXTERNAL_RESEARCH_NON_RUNTIME:
            raise EnvironmentIsolationError(
                "External market research sources cannot be activated for runtime decisions."
            )
        if source.review_status != SourceReviewStatus.REVIEWED:
            raise DomainValidationError(
                f"Source must be in 'reviewed' state before activation "
                f"(current='{source.review_status.value}').",
                code="invalid_source_activation_state",
            )
        return source.model_copy(
            update={
                "review_status": SourceReviewStatus.ACTIVE,
                "activated_by": principal.user_id,
                "activated_at": datetime.now(UTC),
            }
        )

    @staticmethod
    def detect_source_update_impact(
        *,
        updated_source: RegulatorySourceRecord,
        previous_clauses: list[SourceClauseChunk],
        new_clauses: list[SourceClauseChunk],
        manifest: RuleManifest,
        active_case_ids: list[str],
    ) -> SourceUpdateImpactReport:
        """Identify deterministic rules & active cases impacted when a source changes."""
        prev_hashes = {c.clause_ref: c.clause_hash for c in previous_clauses}
        new_hashes = {c.clause_ref: c.clause_hash for c in new_clauses}
        all_refs = set(prev_hashes) | set(new_hashes)
        changed_refs = sorted(
            ref for ref in all_refs if prev_hashes.get(ref) != new_hashes.get(ref)
        )
        # If exact clause refs match, check rule manifest links by clause_reference OR source
        impacted_rules = sorted(
            {
                r.rule_id
                for r in manifest.rules
                if (
                    r.clause_reference in changed_refs
                    or r.clause_reference in prev_hashes
                    or r.source_reference == updated_source.source_code
                )
            }
        )
        return SourceUpdateImpactReport(
            source_id=updated_source.source_id,
            source_code=updated_source.source_code,
            new_version_label=updated_source.version_label,
            affected_clause_refs=changed_refs or sorted(all_refs),
            impacted_rule_ids=impacted_rules,
            impacted_case_ids=list(active_case_ids),
            rules_marked_for_review=bool(impacted_rules),
            audit_note=(
                f"Source '{updated_source.source_code}' updated to {updated_source.version_label}; "
                f"{len(impacted_rules)} rule(s) flagged for mandatory human re-review."
            ),
        )
