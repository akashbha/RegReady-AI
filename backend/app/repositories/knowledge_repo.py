"""Knowledge Engine persistence repositories (dev memory & least-privilege PostgreSQL)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

from psycopg.types.json import Jsonb

from app.core.config import Settings
from app.core.exceptions import (
    DomainValidationError,
    EnvironmentIsolationError,
    NotFoundDomainError,
    ProviderUnconfiguredError,
    UnauthorizedActionError,
)
from app.core.security import AuthPrincipal, UserRole
from app.db import least_privilege_rls_transaction, pooled_tls_connection
from app.modules.knowledge_engine import (
    ParsedPdfPage,
    PermittedUseClass,
    RegulatorySourceRecord,
    SourceClauseChunk,
    SourceEnvironmentClass,
    SourceReviewStatus,
    SourceVaultManager,
    build_synthetic_regulatory_pdf_bytes,
    chunk_regulatory_document,
    compute_sha256_hex,
    parse_pdf_document,
)
from app.modules.knowledge_engine.manifest_citations import (
    MANIFEST_SOURCE_CODE,
    MANIFEST_SOURCE_VERSION,
    manifest_source_text,
    supports_manifest,
)
from app.modules.knowledge_engine.retrieval import (
    RetrievalMode,
    RetrievalQueryFilter,
    RetrievalResponse,
    RetrievedClauseItem,
    build_pgvector_hybrid_sql,
    prepare_multilingual_query,
)
from app.modules.rules_engine.evaluator import RuleManifest


class KnowledgeRepository(Protocol):
    """Persistence contract separating SourceVault/RAG from DB implementation details."""

    def list_sources(
        self,
        *,
        environment: SourceEnvironmentClass | None = None,
        principal: AuthPrincipal,
        historical_source_ids: set[str] | None = None,
    ) -> list[RegulatorySourceRecord]:
        """List registered regulatory sources visible to the authenticated principal."""
        ...

    def get_source(
        self,
        source_id: str,
        *,
        principal: AuthPrincipal,
        historical_source_ids: set[str] | None = None,
    ) -> RegulatorySourceRecord:
        """Retrieve source metadata or raise NotFoundDomainError."""
        ...

    def create_draft_source(
        self,
        source: RegulatorySourceRecord,
        *,
        chunks: list[SourceClauseChunk] | None = None,
        principal: AuthPrincipal,
    ) -> RegulatorySourceRecord:
        """Explicitly insert a new regulatory source strictly in 'draft' status."""
        ...

    def transition_source_status(
        self,
        source_id: str,
        *,
        expected_previous_status: SourceReviewStatus,
        updated_source: RegulatorySourceRecord,
        principal: AuthPrincipal,
    ) -> RegulatorySourceRecord:
        """Lock row, validate expected prior status, and explicitly UPDATE lifecycle."""
        ...

    def save_source(
        self,
        source: RegulatorySourceRecord,
        *,
        chunks: list[SourceClauseChunk] | None = None,
        principal: AuthPrincipal,
        expected_previous_status: SourceReviewStatus | None = None,
    ) -> RegulatorySourceRecord:
        """Persist source metadata via explicit draft INSERT or locked UPDATE."""
        ...

    def list_clauses(
        self,
        *,
        source_id: str | None = None,
        principal: AuthPrincipal,
        historical_source_ids: set[str] | None = None,
    ) -> list[SourceClauseChunk]:
        """List stored source clauses visible to principal, optionally filtered by source_id."""
        ...

    def flag_ruleset_source_change(
        self,
        *,
        impacted_source_id: str,
        principal: AuthPrincipal,
    ) -> None:
        """Mark dependent active ruleset as requiring review after source update."""
        ...

    def complete_source_supersession(
        self,
        *,
        new_source_reviewed: RegulatorySourceRecord,
        new_source_active: RegulatorySourceRecord | None,
        old_source_superseded: RegulatorySourceRecord,
        flag_rules: bool,
        principal: AuthPrincipal,
    ) -> tuple[RegulatorySourceRecord, RegulatorySourceRecord]:
        """Atomically persist successor lifecycle, supersede old source, and flag rulesets."""
        ...

    def query_hybrid_sql(
        self,
        *,
        query: str,
        query_embedding: list[float] | None,
        flt: RetrievalQueryFilter,
        principal: AuthPrincipal,
    ) -> RetrievalResponse:
        """Execute native PostgreSQL tsvector + pgvector HNSW RRF hybrid SQL query."""
        ...


def _validate_principal(principal: AuthPrincipal | None) -> AuthPrincipal:
    if principal is None or not principal.user_id:
        raise UnauthorizedActionError("Authenticated principal context is required.")
    return principal


def _source_visible_to_principal(
    source: RegulatorySourceRecord,
    principal: AuthPrincipal,
    historical_source_ids: set[str] | None = None,
) -> bool:
    if principal.role in {UserRole.REVIEWER, UserRole.ADMIN}:
        return True
    if source.environment_classification != SourceEnvironmentClass.SYNTHETIC_DEV:
        return False
    if not source.is_synthetic or source.permitted_use != PermittedUseClass.SYNTHETIC_DEV:
        return False
    if source.review_status == SourceReviewStatus.ACTIVE:
        return True
    if (
        source.review_status == SourceReviewStatus.SUPERSEDED
        and historical_source_ids
        and source.source_id in historical_source_ids
    ):
        return True
    return False


class InMemoryDevKnowledgeRepository:
    """Explicit dev/test memory store for SourceVault & hybrid retrieval testing."""

    def __init__(self) -> None:
        self._sources: dict[str, RegulatorySourceRecord] = {}
        self._clauses: dict[str, list[SourceClauseChunk]] = {}
        self._ruleset_review_required: dict[str, bool] = {}

    def list_sources(
        self,
        *,
        environment: SourceEnvironmentClass | None = None,
        principal: AuthPrincipal,
        historical_source_ids: set[str] | None = None,
    ) -> list[RegulatorySourceRecord]:
        caller = _validate_principal(principal)
        items = [
            s
            for s in self._sources.values()
            if _source_visible_to_principal(s, caller, historical_source_ids)
        ]
        if environment is not None:
            items = [s for s in items if s.environment_classification == environment]
        return [s.model_copy(deep=True) for s in items]

    def get_source(
        self,
        source_id: str,
        *,
        principal: AuthPrincipal,
        historical_source_ids: set[str] | None = None,
    ) -> RegulatorySourceRecord:
        caller = _validate_principal(principal)
        found = self._sources.get(source_id)
        if found is None or not _source_visible_to_principal(found, caller, historical_source_ids):
            raise NotFoundDomainError(f"Regulatory source '{source_id}' was not found.")
        return found.model_copy(deep=True)

    def create_draft_source(
        self,
        source: RegulatorySourceRecord,
        *,
        chunks: list[SourceClauseChunk] | None = None,
        principal: AuthPrincipal,
    ) -> RegulatorySourceRecord:
        caller = _validate_principal(principal)
        SourceVaultManager.require_reviewer_or_admin(caller, "persist regulatory sources")
        SourceVaultManager.validate_source_environment_boundaries(source)
        if source.review_status != SourceReviewStatus.DRAFT:
            raise DomainValidationError(
                "New regulatory sources must enter SourceVault in 'draft' state.",
                code="draft_required_on_insert",
            )
        if source.source_id in self._sources:
            raise DomainValidationError(
                f"Regulatory source '{source.source_id}' already exists.",
                code="duplicate_source_id",
            )
        if chunks is not None:
            for ch in chunks:
                SourceVaultManager.validate_chunk_embedding_provenance(ch)
        if source.superseded_source_id is not None:
            old_target = self._sources.get(source.superseded_source_id)
            if old_target is None:
                raise NotFoundDomainError(
                    f"Referenced superseded source '{source.superseded_source_id}' was not found."
                )
            SourceVaultManager.validate_supersession(
                new_source=source,
                old_source=old_target,
                existing_sources=list(self._sources.values()),
            )
        stored = source.model_copy(deep=True)
        self._sources[stored.source_id] = stored
        if chunks is not None:
            self._clauses[stored.source_id] = [c.model_copy(deep=True) for c in chunks]
        return stored.model_copy(deep=True)

    def transition_source_status(
        self,
        source_id: str,
        *,
        expected_previous_status: SourceReviewStatus,
        updated_source: RegulatorySourceRecord,
        principal: AuthPrincipal,
    ) -> RegulatorySourceRecord:
        caller = _validate_principal(principal)
        SourceVaultManager.require_reviewer_or_admin(caller, "transition regulatory sources")
        SourceVaultManager.validate_source_environment_boundaries(updated_source)
        current = self._sources.get(source_id)
        if current is None:
            raise NotFoundDomainError(f"Regulatory source '{source_id}' was not found.")
        if current.review_status != expected_previous_status:
            raise DomainValidationError(
                f"Concurrent SourceVault state conflict: expected "
                f"'{expected_previous_status.value}', found '{current.review_status.value}'.",
                code="source_lifecycle_conflict",
            )
        if updated_source.superseded_source_id is not None:
            old_target = self._sources.get(updated_source.superseded_source_id)
            if old_target is None:
                raise NotFoundDomainError(
                    f"Referenced superseded source '{updated_source.superseded_source_id}' "
                    "was not found."
                )
            SourceVaultManager.validate_supersession(
                new_source=updated_source,
                old_source=old_target,
                existing_sources=list(self._sources.values()),
            )
        stored = updated_source.model_copy(deep=True)
        self._sources[source_id] = stored
        return stored.model_copy(deep=True)

    def save_source(
        self,
        source: RegulatorySourceRecord,
        *,
        chunks: list[SourceClauseChunk] | None = None,
        principal: AuthPrincipal,
        expected_previous_status: SourceReviewStatus | None = None,
    ) -> RegulatorySourceRecord:
        existing = self._sources.get(source.source_id)
        if existing is None:
            return self.create_draft_source(source, chunks=chunks, principal=principal)
        prior = expected_previous_status or existing.review_status
        return self.transition_source_status(
            source.source_id,
            expected_previous_status=prior,
            updated_source=source,
            principal=principal,
        )

    def list_clauses(
        self,
        *,
        source_id: str | None = None,
        principal: AuthPrincipal,
        historical_source_ids: set[str] | None = None,
    ) -> list[SourceClauseChunk]:
        caller = _validate_principal(principal)
        visible_ids = {
            s.source_id
            for s in self._sources.values()
            if _source_visible_to_principal(s, caller, historical_source_ids)
        }
        if source_id is not None:
            if source_id not in visible_ids:
                return []
            return [c.model_copy(deep=True) for c in self._clauses.get(source_id, [])]
        out: list[SourceClauseChunk] = []
        for sid, lst in self._clauses.items():
            if sid in visible_ids:
                out.extend(c.model_copy(deep=True) for c in lst)
        return out

    def flag_ruleset_source_change(
        self,
        *,
        impacted_source_id: str,
        principal: AuthPrincipal,
    ) -> None:
        caller = _validate_principal(principal)
        SourceVaultManager.require_reviewer_or_admin(caller, "flag ruleset source impact")
        self._ruleset_review_required[impacted_source_id] = True

    def complete_source_supersession(
        self,
        *,
        new_source_reviewed: RegulatorySourceRecord,
        new_source_active: RegulatorySourceRecord | None,
        old_source_superseded: RegulatorySourceRecord,
        flag_rules: bool,
        principal: AuthPrincipal,
    ) -> tuple[RegulatorySourceRecord, RegulatorySourceRecord]:
        caller = _validate_principal(principal)
        SourceVaultManager.require_reviewer_or_admin(caller, "supersede regulatory sources")
        final_new = new_source_active or new_source_reviewed
        old_current = self._sources.get(old_source_superseded.source_id)
        if old_current is None:
            raise NotFoundDomainError(
                f"Regulatory source '{old_source_superseded.source_id}' was not found."
            )
        SourceVaultManager.validate_supersession(
            new_source=final_new,
            old_source=old_current,
            existing_sources=list(self._sources.values()),
        )
        # Snapshot for atomic rollback in in-memory repository
        sources_snapshot = {k: v.model_copy(deep=True) for k, v in self._sources.items()}
        flags_snapshot = dict(self._ruleset_review_required)
        try:
            if new_source_reviewed.source_id not in self._sources:
                raise NotFoundDomainError(
                    f"Successor source '{new_source_reviewed.source_id}' was not found."
                )
            curr_new_status = self._sources[new_source_reviewed.source_id].review_status
            if curr_new_status == SourceReviewStatus.DRAFT:
                saved_new = self.transition_source_status(
                    new_source_reviewed.source_id,
                    expected_previous_status=SourceReviewStatus.DRAFT,
                    updated_source=new_source_reviewed,
                    principal=caller,
                )
            elif curr_new_status == SourceReviewStatus.REVIEWED:
                saved_new = self._sources[new_source_reviewed.source_id].model_copy(deep=True)
            else:
                raise DomainValidationError(
                    f"Successor source must be 'draft' or 'reviewed', "
                    f"found '{curr_new_status.value}'.",
                    code="source_lifecycle_conflict",
                )
            if new_source_active is not None:
                saved_new = self.transition_source_status(
                    new_source_active.source_id,
                    expected_previous_status=SourceReviewStatus.REVIEWED,
                    updated_source=new_source_active,
                    principal=caller,
                )
            saved_old = self.transition_source_status(
                old_source_superseded.source_id,
                expected_previous_status=old_current.review_status,
                updated_source=old_source_superseded,
                principal=caller,
            )
            if flag_rules:
                self.flag_ruleset_source_change(
                    impacted_source_id=saved_new.source_id,
                    principal=caller,
                )
            return saved_old, saved_new
        except Exception:
            self._sources = sources_snapshot
            self._ruleset_review_required = flags_snapshot
            raise

    def query_hybrid_sql(
        self,
        *,
        query: str,
        query_embedding: list[float] | None,
        flt: RetrievalQueryFilter,
        principal: AuthPrincipal,
    ) -> RetrievalResponse:
        raise NotImplementedError("InMemoryDevKnowledgeRepository uses LocalHybridRetriever.")


class PostgresKnowledgeRepository:
    """PostgreSQL KnowledgeRepository backed by pgvector + GIN FTS (requires 0006)."""

    def __init__(self, settings: Settings):
        self._settings = settings
        self._pre_commit_test_hook: Callable[[], None] | None = None

    @staticmethod
    def _validate_immutable_source_fields(
        locked_row: dict[str, object],
        candidate: RegulatorySourceRecord,
    ) -> None:
        checks = {
            "source_code": (str(locked_row["source_code"]), candidate.source_code),
            "title": (str(locked_row["title"]), candidate.title),
            "issuing_authority": (
                str(locked_row["issuing_authority"]),
                candidate.issuing_authority,
            ),
            "version_label": (str(locked_row["version_label"]), candidate.version_label),
            "checksum_sha256": (str(locked_row["checksum_sha256"]), candidate.checksum_sha256),
            "permitted_use": (str(locked_row["permitted_use"]), candidate.permitted_use.value),
            "journey_code": (str(locked_row["journey_code"]), candidate.journey_code),
            "environment_classification": (
                str(locked_row["environment_classification"]),
                candidate.environment_classification.value,
            ),
            "is_synthetic": (bool(locked_row["is_synthetic"]), candidate.is_synthetic),
        }
        changed = [k for k, (old_v, new_v) in checks.items() if old_v != new_v]
        if changed:
            raise DomainValidationError(
                f"Immutable regulatory source field(s) {changed} cannot be modified; "
                "ingest a successor version instead.",
                code="immutable_source_field_mutation",
            )

    @staticmethod
    def _row_to_source(row: dict[str, object]) -> RegulatorySourceRecord:
        return RegulatorySourceRecord(
            source_id=str(row["id"]),
            source_code=str(row["source_code"]),
            title=str(row["title"]),
            issuing_authority=str(row["issuing_authority"]),
            official_url=str(row["document_url"]) if row.get("document_url") else None,
            document_type=str(row.get("document_type") or "regulatory_guideline"),
            jurisdiction=str(row.get("jurisdiction") or "India"),
            publication_date=row.get("publication_date"),  # type: ignore[arg-type]
            effective_date=row.get("effective_date"),  # type: ignore[arg-type]
            retrieval_date=row.get("retrieval_date") or row["created_at"],  # type: ignore[arg-type]
            version_label=str(row["version_label"]),
            checksum_sha256=str(row["checksum_sha256"]),
            language=str(row.get("language") or "en-IN"),
            permitted_use=str(row.get("permitted_use") or "synthetic_dev"),  # type: ignore[arg-type]
            review_status=str(row.get("review_status") or "draft"),  # type: ignore[arg-type]
            journey_code=str(row.get("journey_code") or "SYNTHETIC-MSME-REG-2026"),
            environment_classification=str(
                row.get("environment_classification") or "synthetic_dev"
            ),  # type: ignore[arg-type]
            is_synthetic=bool(row.get("is_synthetic", True)),
            superseded_source_id=(
                str(row["superseded_source_id"]) if row.get("superseded_source_id") else None
            ),
            ingestion_status=str(row.get("ingestion_status") or "ingested"),
            created_by=str(row.get("ingested_by") or "00000000-0000-4000-8000-000000000000"),
            reviewed_by=str(row["reviewed_by"]) if row.get("reviewed_by") else None,
            activated_by=str(row["activated_by"]) if row.get("activated_by") else None,
            activated_at=row.get("activated_at"),  # type: ignore[arg-type]
            review_notes=str(row["review_notes"]) if row.get("review_notes") else None,
            created_at=row["created_at"],  # type: ignore[arg-type]
        )

    def list_sources(
        self,
        *,
        environment: SourceEnvironmentClass | None = None,
        principal: AuthPrincipal,
        historical_source_ids: set[str] | None = None,
    ) -> list[RegulatorySourceRecord]:
        _ = historical_source_ids
        caller = _validate_principal(principal)
        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with least_privilege_rls_transaction(
                conn,
                user_id=caller.user_id,
                role_claim="authenticated",
                app_role=caller.role.value,
            ) as cur:
                if environment is not None:
                    cur.execute(
                        "SELECT * FROM public.regulatory_sources "
                        "WHERE environment_classification = %s ORDER BY created_at DESC",
                        (environment.value,),
                    )
                else:
                    cur.execute(
                        "SELECT * FROM public.regulatory_sources ORDER BY created_at DESC"
                    )
                return [self._row_to_source(dict(r)) for r in cur.fetchall()]

    def get_source(
        self,
        source_id: str,
        *,
        principal: AuthPrincipal,
        historical_source_ids: set[str] | None = None,
    ) -> RegulatorySourceRecord:
        _ = historical_source_ids
        caller = _validate_principal(principal)
        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with least_privilege_rls_transaction(
                conn,
                user_id=caller.user_id,
                role_claim="authenticated",
                app_role=caller.role.value,
            ) as cur:
                cur.execute(
                    "SELECT * FROM public.regulatory_sources WHERE id = %s",
                    (source_id,),
                )
                row = cur.fetchone()
                if row is None:
                    raise NotFoundDomainError(f"Regulatory source '{source_id}' was not found.")
                return self._row_to_source(dict(row))

    @staticmethod
    def _insert_draft_source_sql() -> str:
        return """
        INSERT INTO public.regulatory_sources (
            id, source_code, title, issuing_authority, jurisdiction, document_url,
            version_label, effective_date, is_synthetic, checksum_sha256,
            ingestion_status, ingested_by, document_type, publication_date,
            retrieval_date, language, permitted_use, review_status, journey_code,
            environment_classification, superseded_source_id, reviewed_by, review_notes,
            activated_by, activated_at, created_at
        )
        VALUES (
            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
        )
        RETURNING *
        """

    @staticmethod
    def _update_source_lifecycle_sql() -> str:
        return """
        UPDATE public.regulatory_sources
        SET review_status = %s,
            superseded_source_id = %s,
            reviewed_by = COALESCE(reviewed_by, %s),
            review_notes = COALESCE(%s, review_notes),
            activated_by = COALESCE(activated_by, %s),
            activated_at = COALESCE(activated_at, %s)
        WHERE id = %s
          AND review_status = %s
        RETURNING *
        """

    @staticmethod
    def _insert_clause_sql() -> str:
        return """
        INSERT INTO public.source_clauses (
            id, source_id, clause_ref, section_title, clause_text,
            clause_hash, metadata_json, embedding, page_number,
            parent_clause_ref, clause_type, embedding_model,
            embedding_version, embedding_dimension, content_hash
        )
        VALUES (
            %s, %s, %s, %s, %s, %s, %s, %s::vector(1536),
            %s, %s, %s, %s, %s, %s, %s
        )
        """

    @staticmethod
    def _source_params(source: RegulatorySourceRecord) -> tuple[object, ...]:
        return (
            source.source_id,
            source.source_code,
            source.title,
            source.issuing_authority,
            source.jurisdiction,
            source.official_url,
            source.version_label,
            source.effective_date,
            source.is_synthetic,
            source.checksum_sha256,
            source.ingestion_status,
            source.created_by,
            source.document_type,
            source.publication_date,
            source.retrieval_date,
            source.language,
            source.permitted_use.value,
            source.review_status.value,
            source.journey_code,
            source.environment_classification.value,
            source.superseded_source_id,
            source.reviewed_by,
            source.review_notes,
            source.activated_by,
            source.activated_at,
            source.created_at,
        )

    @staticmethod
    def _exec_transition_in_cur(
        cur: object,
        *,
        source_id: str,
        expected_previous_status: SourceReviewStatus,
        updated_source: RegulatorySourceRecord,
    ) -> dict[str, object]:
        cur.execute(  # type: ignore[attr-defined]
            PostgresKnowledgeRepository._update_source_lifecycle_sql(),
            (
                updated_source.review_status.value,
                updated_source.superseded_source_id,
                updated_source.reviewed_by,
                updated_source.review_notes,
                updated_source.activated_by,
                updated_source.activated_at,
                source_id,
                expected_previous_status.value,
            ),
        )
        row = cur.fetchone()  # type: ignore[attr-defined]
        if row is None:
            raise DomainValidationError(
                f"Concurrent SourceVault state conflict while transitioning '{source_id}' "
                f"from '{expected_previous_status.value}' to "
                f"'{updated_source.review_status.value}'.",
                code="source_lifecycle_conflict",
            )
        return dict(row)

    def create_draft_source(
        self,
        source: RegulatorySourceRecord,
        *,
        chunks: list[SourceClauseChunk] | None = None,
        principal: AuthPrincipal,
    ) -> RegulatorySourceRecord:
        caller = _validate_principal(principal)
        SourceVaultManager.validate_source_environment_boundaries(source)
        if source.review_status != SourceReviewStatus.DRAFT:
            raise DomainValidationError(
                "New regulatory sources must enter PostgreSQL in 'draft' status.",
                code="draft_required_on_insert",
            )
        if chunks:
            for ch in chunks:
                SourceVaultManager.validate_chunk_embedding_provenance(ch)
        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with least_privilege_rls_transaction(
                conn,
                user_id=caller.user_id,
                role_claim="authenticated",
                app_role=caller.role.value,
            ) as cur:
                cur.execute(self._insert_draft_source_sql(), self._source_params(source))
                saved_row = dict(cur.fetchone() or {})
                if chunks:
                    for ch in chunks:
                        vec_lit = (
                            "[" + ",".join(str(x) for x in ch.embedding) + "]"
                            if ch.embedding
                            else None
                        )
                        cur.execute(
                            self._insert_clause_sql(),
                            (
                                ch.clause_id,
                                source.source_id,
                                ch.clause_ref,
                                ch.section_title,
                                ch.clause_text,
                                ch.clause_hash,
                                Jsonb(ch.metadata_json),
                                vec_lit,
                                ch.page_number,
                                ch.parent_clause_ref,
                                ch.clause_type.value,
                                ch.embedding_model,
                                ch.embedding_version,
                                ch.embedding_dimension,
                                ch.clause_hash,
                            ),
                        )
                return self._row_to_source(saved_row)

    def transition_source_status(
        self,
        source_id: str,
        *,
        expected_previous_status: SourceReviewStatus,
        updated_source: RegulatorySourceRecord,
        principal: AuthPrincipal,
    ) -> RegulatorySourceRecord:
        caller = _validate_principal(principal)
        SourceVaultManager.validate_source_environment_boundaries(updated_source)
        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with least_privilege_rls_transaction(
                conn,
                user_id=caller.user_id,
                role_claim="authenticated",
                app_role=caller.role.value,
            ) as cur:
                cur.execute(
                    "SELECT * FROM public.regulatory_sources WHERE id = %s FOR UPDATE",
                    (source_id,),
                )
                locked = cur.fetchone()
                if locked is None:
                    raise NotFoundDomainError(f"Regulatory source '{source_id}' was not found.")
                locked_dict = dict(locked)
                self._validate_immutable_source_fields(locked_dict, updated_source)
                if str(locked_dict["review_status"]) != expected_previous_status.value:
                    raise DomainValidationError(
                        f"Expected source '{source_id}' in '{expected_previous_status.value}', "
                        f"found '{locked_dict['review_status']}'.",
                        code="source_lifecycle_conflict",
                    )
                updated_row = self._exec_transition_in_cur(
                    cur,
                    source_id=source_id,
                    expected_previous_status=expected_previous_status,
                    updated_source=updated_source,
                )
                return self._row_to_source(updated_row)

    def save_source(
        self,
        source: RegulatorySourceRecord,
        *,
        chunks: list[SourceClauseChunk] | None = None,
        principal: AuthPrincipal,
        expected_previous_status: SourceReviewStatus | None = None,
    ) -> RegulatorySourceRecord:
        caller = _validate_principal(principal)
        SourceVaultManager.validate_source_environment_boundaries(source)
        if chunks:
            for ch in chunks:
                SourceVaultManager.validate_chunk_embedding_provenance(ch)
        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with least_privilege_rls_transaction(
                conn,
                user_id=caller.user_id,
                role_claim="authenticated",
                app_role=caller.role.value,
            ) as cur:
                cur.execute(
                    "SELECT review_status FROM public.regulatory_sources WHERE id = %s FOR UPDATE",
                    (source.source_id,),
                )
                locked = cur.fetchone()
                if locked is None:
                    if source.review_status != SourceReviewStatus.DRAFT:
                        raise DomainValidationError(
                            "New regulatory sources must enter PostgreSQL in 'draft' status.",
                            code="draft_required_on_insert",
                        )
                    cur.execute(self._insert_draft_source_sql(), self._source_params(source))
                    saved_row = dict(cur.fetchone() or {})
                    if chunks:
                        for ch in chunks:
                            vec_lit = (
                                "[" + ",".join(str(x) for x in ch.embedding) + "]"
                                if ch.embedding
                                else None
                            )
                            cur.execute(
                                self._insert_clause_sql(),
                                (
                                    ch.clause_id,
                                    source.source_id,
                                    ch.clause_ref,
                                    ch.section_title,
                                    ch.clause_text,
                                    ch.clause_hash,
                                    Jsonb(ch.metadata_json),
                                    vec_lit,
                                    ch.page_number,
                                    ch.parent_clause_ref,
                                    ch.clause_type.value,
                                    ch.embedding_model,
                                    ch.embedding_version,
                                    ch.embedding_dimension,
                                    ch.clause_hash,
                                ),
                            )
                    return self._row_to_source(saved_row)

                prior = expected_previous_status or SourceReviewStatus(str(locked["review_status"]))
                if str(locked["review_status"]) != prior.value:
                    raise DomainValidationError(
                        f"Expected source '{source.source_id}' in '{prior.value}', "
                        f"found '{locked['review_status']}'.",
                        code="source_lifecycle_conflict",
                    )
                updated_row = self._exec_transition_in_cur(
                    cur,
                    source_id=source.source_id,
                    expected_previous_status=prior,
                    updated_source=source,
                )
                if chunks:
                    for ch in chunks:
                        vec_lit = (
                            "[" + ",".join(str(x) for x in ch.embedding) + "]"
                            if ch.embedding
                            else None
                        )
                        cur.execute(
                            """
                            UPDATE public.source_clauses
                            SET embedding = COALESCE(%s::vector(1536), embedding),
                                embedding_model = COALESCE(%s, embedding_model),
                                embedding_version = COALESCE(%s, embedding_version),
                                embedding_dimension = COALESCE(%s, embedding_dimension),
                                content_hash = COALESCE(%s, content_hash)
                            WHERE source_id = %s AND clause_ref = %s
                            """,
                            (
                                vec_lit,
                                ch.embedding_model,
                                ch.embedding_version,
                                ch.embedding_dimension,
                                ch.clause_hash,
                                source.source_id,
                                ch.clause_ref,
                            ),
                        )
                return self._row_to_source(updated_row)

    def list_clauses(
        self,
        *,
        source_id: str | None = None,
        principal: AuthPrincipal,
        historical_source_ids: set[str] | None = None,
    ) -> list[SourceClauseChunk]:
        _ = historical_source_ids
        caller = _validate_principal(principal)
        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with least_privilege_rls_transaction(
                conn,
                user_id=caller.user_id,
                role_claim="authenticated",
                app_role=caller.role.value,
            ) as cur:
                base_sql = (
                    "SELECT sc.*, rs.source_code, rs.version_label "
                    "FROM public.source_clauses sc "
                    "JOIN public.regulatory_sources rs ON rs.id = sc.source_id "
                )
                if source_id:
                    cur.execute(
                        f"{base_sql} WHERE sc.source_id = %s ORDER BY sc.page_number",
                        (source_id,),
                    )
                else:
                    cur.execute(f"{base_sql} ORDER BY sc.created_at")
                out: list[SourceClauseChunk] = []
                for r in cur.fetchall():
                    emb = None
                    raw_emb = r.get("embedding")
                    if isinstance(raw_emb, str) and raw_emb.startswith("["):
                        emb = [float(x) for x in raw_emb.strip("[]").split(",") if x]
                    out.append(
                        SourceClauseChunk(
                            clause_id=str(r["id"]),
                            source_id=str(r["source_id"]),
                            source_code=str(r["source_code"]),
                            source_version=str(r["version_label"]),
                            clause_ref=str(r["clause_ref"]),
                            parent_clause_ref=r.get("parent_clause_ref"),
                            section_title=str(r.get("section_title") or ""),
                            clause_type=str(r.get("clause_type") or "section"),  # type: ignore[arg-type]
                            page_number=int(r.get("page_number") or 1),
                            clause_text=str(r["clause_text"]),
                            clause_hash=str(r["clause_hash"]),
                            metadata_json=dict(r.get("metadata_json") or {}),
                            embedding=emb,
                            embedding_model=r.get("embedding_model"),
                            embedding_version=r.get("embedding_version"),
                            embedding_dimension=r.get("embedding_dimension"),
                        )
                    )
                return out

    def flag_ruleset_source_change(
        self,
        *,
        impacted_source_id: str,
        principal: AuthPrincipal,
    ) -> None:
        caller = _validate_principal(principal)
        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with least_privilege_rls_transaction(
                conn,
                user_id=caller.user_id,
                role_claim="authenticated",
                app_role=caller.role.value,
            ) as cur:
                cur.execute("SELECT public.flag_ruleset_source_impact(%s)", (impacted_source_id,))

    def complete_source_supersession(
        self,
        *,
        new_source_reviewed: RegulatorySourceRecord,
        new_source_active: RegulatorySourceRecord | None,
        old_source_superseded: RegulatorySourceRecord,
        flag_rules: bool,
        principal: AuthPrincipal,
    ) -> tuple[RegulatorySourceRecord, RegulatorySourceRecord]:
        """Atomically lock rows, transition successor, supersede old source, and flag rules."""
        caller = _validate_principal(principal)
        SourceVaultManager.validate_source_environment_boundaries(
            new_source_active or new_source_reviewed
        )
        lock_ids = sorted({old_source_superseded.source_id, new_source_reviewed.source_id})
        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with least_privilege_rls_transaction(
                conn,
                user_id=caller.user_id,
                role_claim="authenticated",
                app_role=caller.role.value,
            ) as cur:
                # 0. Lock both rows deterministically to prevent concurrent race anomalies
                cur.execute(
                    "SELECT * FROM public.regulatory_sources "
                    "WHERE id = ANY(%s::uuid[]) ORDER BY id FOR UPDATE",
                    (lock_ids,),
                )
                locked_rows = {str(r["id"]): dict(r) for r in cur.fetchall()}
                if old_source_superseded.source_id not in locked_rows:
                    raise NotFoundDomainError(
                        f"Regulatory source '{old_source_superseded.source_id}' was not found."
                    )
                if new_source_reviewed.source_id not in locked_rows:
                    raise NotFoundDomainError(
                        f"Successor source '{new_source_reviewed.source_id}' was not found."
                    )

                old_locked = locked_rows[old_source_superseded.source_id]
                new_locked = locked_rows[new_source_reviewed.source_id]
                self._validate_immutable_source_fields(old_locked, old_source_superseded)
                self._validate_immutable_source_fields(
                    new_locked, new_source_active or new_source_reviewed
                )
                old_prior_status = str(old_locked["review_status"])
                new_prior_status = str(new_locked["review_status"])
                if new_prior_status not in {
                    SourceReviewStatus.DRAFT.value,
                    SourceReviewStatus.REVIEWED.value,
                }:
                    raise DomainValidationError(
                        f"Successor source must be 'draft' or 'reviewed', "
                        f"found '{new_prior_status}'.",
                        code="source_lifecycle_conflict",
                    )
                if old_prior_status not in {
                    SourceReviewStatus.REVIEWED.value,
                    SourceReviewStatus.ACTIVE.value,
                }:
                    raise DomainValidationError(
                        f"Old source must be 'reviewed' or 'active', found '{old_prior_status}'.",
                        code="source_lifecycle_conflict",
                    )

                # 1. Explicit UPDATEs: successor draft -> reviewed -> (optional) active
                if new_prior_status == SourceReviewStatus.DRAFT.value:
                    final_new_row = self._exec_transition_in_cur(
                        cur,
                        source_id=new_source_reviewed.source_id,
                        expected_previous_status=SourceReviewStatus.DRAFT,
                        updated_source=new_source_reviewed,
                    )
                else:
                    cur.execute(
                        "SELECT * FROM public.regulatory_sources WHERE id = %s",
                        (new_source_reviewed.source_id,),
                    )
                    final_new_row = dict(cur.fetchone() or {})
                if new_source_active is not None:
                    final_new_row = self._exec_transition_in_cur(
                        cur,
                        source_id=new_source_active.source_id,
                        expected_previous_status=SourceReviewStatus.REVIEWED,
                        updated_source=new_source_active,
                    )

                # 2. Explicit UPDATE: previous source -> superseded
                old_row = self._exec_transition_in_cur(
                    cur,
                    source_id=old_source_superseded.source_id,
                    expected_previous_status=SourceReviewStatus(old_prior_status),
                    updated_source=old_source_superseded,
                )

                # 3. Atomic RPC: flag rulesets + invalidate current packs + write audit logs
                if flag_rules:
                    cur.execute(
                        "SELECT public.flag_ruleset_source_impact(%s)",
                        (new_source_reviewed.source_id,),
                    )
                if self._pre_commit_test_hook is not None:
                    self._pre_commit_test_hook()
                return self._row_to_source(old_row), self._row_to_source(final_new_row)

    def query_hybrid_sql(
        self,
        *,
        query: str,
        query_embedding: list[float] | None,
        flt: RetrievalQueryFilter,
        principal: AuthPrincipal,
    ) -> RetrievalResponse:
        """Execute native PostgreSQL tsvector + pgvector HNSW RRF hybrid SQL query."""
        import time

        caller = _validate_principal(principal)
        t0 = time.perf_counter_ns()
        orig_q, norm_q, nums = prepare_multilingual_query(query)
        vec_lit = "[" + ",".join(str(x) for x in query_embedding) + "]" if query_embedding else None
        sql, params = build_pgvector_hybrid_sql(
            journey_code=flt.journey_code,
            environment_classification=flt.environment_classification.value,
            query_text=norm_q,
            query_vector_literal=vec_lit,
            top_k=flt.top_k,
        )
        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with least_privilege_rls_transaction(
                conn,
                user_id=caller.user_id,
                role_claim="authenticated",
                app_role=caller.role.value,
            ) as cur:
                cur.execute(sql, params)
                rows = [dict(r) for r in cur.fetchall()]
                src_ids = list({str(r["source_id"]) for r in rows})
                sources_by_id: dict[str, RegulatorySourceRecord] = {}
                if src_ids:
                    cur.execute(
                        "SELECT * FROM public.regulatory_sources WHERE id = ANY(%s::uuid[])",
                        (src_ids,),
                    )
                    sources_by_id = {
                        str(r["id"]): self._row_to_source(dict(r)) for r in cur.fetchall()
                    }
        elapsed = round((time.perf_counter_ns() - t0) / 1_000_000.0, 3)
        items: list[RetrievedClauseItem] = []
        for idx, r in enumerate(rows):
            src = sources_by_id.get(str(r["source_id"]))
            if src is None:
                continue
            ch = SourceClauseChunk(
                clause_id=str(r["id"]),
                source_id=str(r["source_id"]),
                source_code=str(r["source_code"]),
                source_version=str(r["version_label"]),
                clause_ref=str(r["clause_ref"]),
                section_title=str(r.get("section_title") or ""),
                page_number=int(r.get("page_number") or 1),
                clause_text=str(r["clause_text"]),
                clause_hash=str(r["clause_hash"]),
            )
            items.append(
                RetrievedClauseItem(
                    chunk=ch,
                    source=src,
                    keyword_score=round(float(r.get("kw_score") or 0.0), 4),
                    vector_score=round(float(r.get("vec_score") or 0.0), 4),
                    fused_score=round(float(r.get("rrf_score") or 0.0), 6),
                    rank=idx + 1,
                    retrieval_method="hybrid_pgvector_sql",
                )
            )
        if not items:
            return RetrievalResponse(
                query_original=orig_q,
                query_normalized=norm_q,
                numeric_tokens_preserved=nums,
                mode=RetrievalMode.HYBRID,
                results=[],
                abstained=True,
                abstention_reason="No PostgreSQL clauses met keyword or vector support threshold.",
                retrieval_latency_ms=elapsed,
            )
        return RetrievalResponse(
            query_original=query,
            query_normalized=norm_q,
            numeric_tokens_preserved=nums,
            mode=RetrievalMode.HYBRID,
            results=items,
            abstained=False,
            retrieval_latency_ms=elapsed,
        )


_DEV_MEMORY_KNOWLEDGE_REPO = InMemoryDevKnowledgeRepository()


_SEED_ADMIN_PRINCIPAL = AuthPrincipal(
    user_id="00000000-0000-4000-8000-000000000001",
    role="admin",  # type: ignore[arg-type]
)


async def seed_synthetic_knowledge_if_empty(
    repo: InMemoryDevKnowledgeRepository,
    *,
    manifest: RuleManifest,
) -> None:
    """Populate default active SYNTHETIC-MSME-REG-2026 fixture PDF chunks for dev/E2E tests."""
    _ = manifest
    if repo.list_sources(
        environment=SourceEnvironmentClass.SYNTHETIC_DEV,
        principal=_SEED_ADMIN_PRINCIPAL,
    ):
        return
    pdf_bytes = build_synthetic_regulatory_pdf_bytes()
    checksum = compute_sha256_hex(pdf_bytes)
    draft_src = RegulatorySourceRecord(
        source_code="SYNTHETIC-MSME-REG-2026",
        title="Synthetic Prototype MSME Registration & Inspection Fixture PDF",
        issuing_authority="RegReady Synthetic Fixture Board (NOT GOVT)",
        document_type="synthetic_fixture",
        jurisdiction="India",
        version_label="1.0.0-synthetic",
        checksum_sha256=checksum,
        language="en-IN",
        permitted_use="synthetic_dev",  # type: ignore[arg-type]
        review_status=SourceReviewStatus.DRAFT,
        journey_code="SYNTHETIC-MSME-REG-2026",
        environment_classification=SourceEnvironmentClass.SYNTHETIC_DEV,
        is_synthetic=True,
        created_by=_SEED_ADMIN_PRINCIPAL.user_id,
    )
    parsed = await parse_pdf_document(pdf_bytes)
    chunks = chunk_regulatory_document(pages=parsed.pages, source=draft_src)
    created = repo.create_draft_source(draft_src, chunks=chunks, principal=_SEED_ADMIN_PRINCIPAL)
    reviewed = SourceVaultManager.review_source(
        source=created,
        principal=_SEED_ADMIN_PRINCIPAL,
        approve=True,
        review_notes="Default synthetic fixture seed reviewed",
    )
    reviewed_saved = repo.transition_source_status(
        created.source_id,
        expected_previous_status=SourceReviewStatus.DRAFT,
        updated_source=reviewed,
        principal=_SEED_ADMIN_PRINCIPAL,
    )
    activated = SourceVaultManager.activate_source(
        source=reviewed_saved,
        principal=_SEED_ADMIN_PRINCIPAL,
        organizer_journey_confirmed=False,
    )
    repo.transition_source_status(
        created.source_id,
        expected_previous_status=SourceReviewStatus.REVIEWED,
        updated_source=activated,
        principal=_SEED_ADMIN_PRINCIPAL,
    )


def seed_synthetic_manifest_source_if_missing(
    repo: InMemoryDevKnowledgeRepository, *, manifest: RuleManifest
) -> None:
    """Explicit dev/test seed; never overwrite or reactivate an existing source."""
    if not isinstance(repo, InMemoryDevKnowledgeRepository) or not supports_manifest(manifest):
        raise DomainValidationError("Canonical manifest seeding is limited to the dev fixture.")
    existing = repo.list_sources(
        environment=SourceEnvironmentClass.SYNTHETIC_DEV, principal=_SEED_ADMIN_PRINCIPAL
    )
    if any(source.source_code == MANIFEST_SOURCE_CODE for source in existing):
        return
    raw_text = manifest_source_text()
    source = RegulatorySourceRecord(
        source_code=MANIFEST_SOURCE_CODE,
        title="Synthetic Deterministic Rule Manifest (Non-Official Fixture)",
        issuing_authority="RegReady Synthetic Fixture Board (NOT GOVT)",
        document_type="synthetic_fixture",
        version_label=MANIFEST_SOURCE_VERSION,
        checksum_sha256=compute_sha256_hex(raw_text.encode("utf-8")),
        journey_code=manifest.journey_id,
        permitted_use=PermittedUseClass.SYNTHETIC_DEV,
        environment_classification=SourceEnvironmentClass.SYNTHETIC_DEV,
        is_synthetic=True,
        created_by=_SEED_ADMIN_PRINCIPAL.user_id,
    )
    chunks = chunk_regulatory_document(
        pages=[ParsedPdfPage(page_number=1, native_text=raw_text, combined_text=raw_text)],
        source=source,
    )
    created = repo.create_draft_source(source, chunks=chunks, principal=_SEED_ADMIN_PRINCIPAL)
    reviewed = SourceVaultManager.review_source(
        source=created, principal=_SEED_ADMIN_PRINCIPAL, approve=True,
        review_notes="Canonical non-official deterministic manifest fixture",
    )
    reviewed = repo.transition_source_status(
        created.source_id, expected_previous_status=SourceReviewStatus.DRAFT,
        updated_source=reviewed, principal=_SEED_ADMIN_PRINCIPAL,
    )
    active = SourceVaultManager.activate_source(
        source=reviewed, principal=_SEED_ADMIN_PRINCIPAL, organizer_journey_confirmed=False
    )
    repo.transition_source_status(
        created.source_id, expected_previous_status=SourceReviewStatus.REVIEWED,
        updated_source=active, principal=_SEED_ADMIN_PRINCIPAL,
    )


def get_knowledge_repository(settings: Settings) -> KnowledgeRepository:
    """Resolve active KnowledgeRepository; fail closed in prod/PostgreSQL mode."""
    if settings.is_supabase_configured or (
        settings.app_database_url and settings.app_database_url.get_secret_value().strip()
    ):
        if not (settings.app_database_url and settings.app_database_url.get_secret_value().strip()):
            raise ProviderUnconfiguredError("database-runtime", "APP_DATABASE_URL")
        return PostgresKnowledgeRepository(settings)
    if settings.is_dev_memory_repository_active:
        return _DEV_MEMORY_KNOWLEDGE_REPO
    if settings.is_production_like:
        raise EnvironmentIsolationError(
            "Production/staging mode requires PostgreSQL KnowledgeRepository."
        )
    raise ProviderUnconfiguredError("persistence", "APP_DATABASE_URL or DEV_REPOSITORY_MODE=memory")


def reset_dev_memory_knowledge_repository() -> None:
    """Clear in-memory dev SourceVault state strictly between tests."""
    _DEV_MEMORY_KNOWLEDGE_REPO._sources.clear()
    _DEV_MEMORY_KNOWLEDGE_REPO._clauses.clear()
    _DEV_MEMORY_KNOWLEDGE_REPO._ruleset_review_required.clear()
