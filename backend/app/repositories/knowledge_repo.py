"""Knowledge Engine persistence repositories (dev memory & least-privilege PostgreSQL)."""

from __future__ import annotations

from typing import Protocol

from psycopg.types.json import Jsonb

from app.core.config import Settings
from app.core.exceptions import (
    EnvironmentIsolationError,
    NotFoundDomainError,
    ProviderUnconfiguredError,
    UnauthorizedActionError,
)
from app.core.security import AuthPrincipal
from app.db import least_privilege_rls_transaction, pooled_tls_connection
from app.modules.knowledge_engine import (
    RegulatorySourceRecord,
    SourceClauseChunk,
    SourceEnvironmentClass,
    SourceReviewStatus,
    build_synthetic_regulatory_pdf_bytes,
    chunk_regulatory_document,
    compute_sha256_hex,
    parse_pdf_document,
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
    ) -> list[RegulatorySourceRecord]:
        """List registered regulatory sources cleanly."""
        ...

    def get_source(self, source_id: str) -> RegulatorySourceRecord:
        """Retrieve source metadata or raise NotFoundDomainError."""
        ...

    def save_source(
        self,
        source: RegulatorySourceRecord,
        *,
        chunks: list[SourceClauseChunk] | None = None,
        principal: AuthPrincipal,
    ) -> RegulatorySourceRecord:
        """Persist source metadata and clause chunks."""
        ...

    def list_clauses(self, *, source_id: str | None = None) -> list[SourceClauseChunk]:
        """List stored source clauses optionally filtered by source_id."""
        ...

    def flag_ruleset_source_change(
        self,
        *,
        impacted_source_id: str,
        principal: AuthPrincipal,
    ) -> None:
        """Mark dependent active ruleset as requiring review after source update."""
        ...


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
    ) -> list[RegulatorySourceRecord]:
        items = list(self._sources.values())
        if environment is not None:
            items = [s for s in items if s.environment_classification == environment]
        return [s.model_copy(deep=True) for s in items]

    def get_source(self, source_id: str) -> RegulatorySourceRecord:
        found = self._sources.get(source_id)
        if found is None:
            raise NotFoundDomainError(f"Regulatory source '{source_id}' was not found.")
        return found.model_copy(deep=True)

    def save_source(
        self,
        source: RegulatorySourceRecord,
        *,
        chunks: list[SourceClauseChunk] | None = None,
        principal: AuthPrincipal,
    ) -> RegulatorySourceRecord:
        _ = principal
        stored = source.model_copy(deep=True)
        self._sources[stored.source_id] = stored
        if chunks is not None:
            self._clauses[stored.source_id] = [c.model_copy(deep=True) for c in chunks]
        return stored.model_copy(deep=True)

    def list_clauses(self, *, source_id: str | None = None) -> list[SourceClauseChunk]:
        if source_id is not None:
            return [c.model_copy(deep=True) for c in self._clauses.get(source_id, [])]
        out: list[SourceClauseChunk] = []
        for lst in self._clauses.values():
            out.extend(c.model_copy(deep=True) for c in lst)
        return out

    def flag_ruleset_source_change(
        self,
        *,
        impacted_source_id: str,
        principal: AuthPrincipal,
    ) -> None:
        _ = principal
        self._ruleset_review_required[impacted_source_id] = True


class PostgresKnowledgeRepository:
    """PostgreSQL KnowledgeRepository backed by pgvector + GIN FTS (requires 0006)."""

    def __init__(self, settings: Settings):
        self._settings = settings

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
            activated_by=str(row["activated_by"]) if row.get("activated_by") else None,
            activated_at=row.get("activated_at"),  # type: ignore[arg-type]
            created_at=row["created_at"],  # type: ignore[arg-type]
        )

    def list_sources(
        self,
        *,
        environment: SourceEnvironmentClass | None = None,
    ) -> list[RegulatorySourceRecord]:
        # System read requires active principal context when called from FastAPI route
        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT set_config('request.jwt.claim.role', 'authenticated', true)"
                    )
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

    def get_source(self, source_id: str) -> RegulatorySourceRecord:
        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT * FROM public.regulatory_sources WHERE id = %s",
                        (source_id,),
                    )
                    row = cur.fetchone()
                    if row is None:
                        raise NotFoundDomainError(f"Regulatory source '{source_id}' was not found.")
                    return self._row_to_source(dict(row))

    def save_source(
        self,
        source: RegulatorySourceRecord,
        *,
        chunks: list[SourceClauseChunk] | None = None,
        principal: AuthPrincipal,
    ) -> RegulatorySourceRecord:
        if not principal:
            raise UnauthorizedActionError("Authenticated principal required.")
        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with least_privilege_rls_transaction(
                conn,
                user_id=principal.user_id,
                role_claim="authenticated",
                app_role=principal.role.value,
            ) as cur:
                cur.execute(
                    """
                    INSERT INTO public.regulatory_sources (
                        id, source_code, title, issuing_authority, jurisdiction, document_url,
                        version_label, effective_date, is_synthetic, checksum_sha256,
                        ingestion_status, ingested_by, document_type, publication_date,
                        retrieval_date, language, permitted_use, review_status, journey_code,
                        environment_classification, superseded_source_id, activated_by,
                        activated_at, created_at
                    )
                    VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                    )
                    ON CONFLICT (id) DO UPDATE SET
                        review_status = EXCLUDED.review_status,
                        superseded_source_id = EXCLUDED.superseded_source_id,
                        activated_by = EXCLUDED.activated_by,
                        activated_at = EXCLUDED.activated_at
                    RETURNING *
                    """,
                    (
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
                        source.activated_by,
                        source.activated_at,
                        source.created_at,
                    ),
                )
                saved_row = dict(cur.fetchone() or {})
                if chunks:
                    for ch in chunks:
                        vec_lit = (
                            "[" + ",".join(str(x) for x in ch.embedding) + "]"
                            if ch.embedding
                            else None
                        )
                        cur.execute(
                            """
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
                            ON CONFLICT (source_id, clause_ref) DO UPDATE SET
                                embedding = COALESCE(
                                    EXCLUDED.embedding,
                                    public.source_clauses.embedding
                                ),
                                embedding_model = EXCLUDED.embedding_model,
                                embedding_dimension = EXCLUDED.embedding_dimension
                            """,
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

    def list_clauses(self, *, source_id: str | None = None) -> list[SourceClauseChunk]:
        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with conn.transaction():
                with conn.cursor() as cur:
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
        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with least_privilege_rls_transaction(
                conn,
                user_id=principal.user_id,
                role_claim="authenticated",
                app_role=principal.role.value,
            ) as cur:
                cur.execute(
                    """
                    UPDATE public.rulesets
                    SET source_change_review_required = true,
                        impacted_by_source_id = %s
                    WHERE is_synthetic = true
                    """,
                    (impacted_source_id,),
                )

    def query_hybrid_sql(
        self,
        *,
        query: str,
        query_embedding: list[float] | None,
        flt: RetrievalQueryFilter,
    ) -> RetrievalResponse:
        """Execute native PostgreSQL tsvector + pgvector HNSW RRF hybrid SQL query."""
        import time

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
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute(sql, params)
                    rows = [dict(r) for r in cur.fetchall()]
        elapsed = round((time.perf_counter_ns() - t0) / 1_000_000.0, 3)
        sources_by_id = {s.source_id: s for s in self.list_sources(environment=None)}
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


async def seed_synthetic_knowledge_if_empty(
    repo: InMemoryDevKnowledgeRepository,
    *,
    manifest: RuleManifest,
) -> None:
    """Populate default active SYNTHETIC-MSME-REG-2026 fixture PDF chunks for dev/E2E tests."""
    _ = manifest
    if repo.list_sources(environment=SourceEnvironmentClass.SYNTHETIC_DEV):
        return
    pdf_bytes = build_synthetic_regulatory_pdf_bytes()
    checksum = compute_sha256_hex(pdf_bytes)
    src = RegulatorySourceRecord(
        source_code="SYNTHETIC-MSME-REG-2026",
        title="Synthetic Prototype MSME Registration & Inspection Fixture PDF",
        issuing_authority="RegReady Synthetic Fixture Board (NOT GOVT)",
        document_type="synthetic_fixture",
        jurisdiction="India",
        version_label="1.0.0-synthetic",
        checksum_sha256=checksum,
        language="en-IN",
        permitted_use="synthetic_dev",  # type: ignore[arg-type]
        review_status=SourceReviewStatus.ACTIVE,
        journey_code="SYNTHETIC-MSME-REG-2026",
        environment_classification=SourceEnvironmentClass.SYNTHETIC_DEV,
        is_synthetic=True,
        created_by="00000000-0000-4000-8000-000000000001",
        reviewed_by="00000000-0000-4000-8000-000000000001",
        activated_by="00000000-0000-4000-8000-000000000001",
    )
    parsed = await parse_pdf_document(pdf_bytes)
    chunks = chunk_regulatory_document(pages=parsed.pages, source=src)
    repo.save_source(
        src,
        chunks=chunks,
        principal=AuthPrincipal(
            user_id="00000000-0000-4000-8000-000000000001",
            role="admin",  # type: ignore[arg-type]
        ),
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
