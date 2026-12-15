"""Regression security & governance tests for Migration 0006 corrections."""

from __future__ import annotations

import io
from contextlib import contextmanager
from datetime import UTC, datetime

import jwt
import psycopg
import pytest
from fastapi.testclient import TestClient
from PIL import Image
from pydantic import SecretStr

from app.core.config import Settings, get_settings
from app.core.exceptions import (
    DomainValidationError,
    EnvironmentIsolationError,
    NotFoundDomainError,
    UnauthorizedActionError,
)
from app.core.security import AuthPrincipal, UserRole
from app.main import create_app
from app.modules.knowledge_engine import (
    PermittedUseClass,
    RegulatorySourceRecord,
    SourceClauseChunk,
    SourceEnvironmentClass,
    SourceReviewStatus,
    SourceVaultManager,
    compute_sha256_hex,
)
from app.modules.knowledge_engine.retrieval import RetrievalQueryFilter
from app.repositories import reset_dev_memory_repository
from app.repositories.knowledge_repo import (
    InMemoryDevKnowledgeRepository,
    PostgresKnowledgeRepository,
    reset_dev_memory_knowledge_repository,
)


def _principal(uid: str, role: UserRole = UserRole.MSME_APPLICANT) -> AuthPrincipal:
    return AuthPrincipal(user_id=uid, role=role)


def _draft_source(
    *,
    source_code: str = "SYN-SEC-TEST",
    version_label: str = "1.0.0",
    seed: bytes = b"sec-seed-1",
    env: SourceEnvironmentClass = SourceEnvironmentClass.SYNTHETIC_DEV,
    permitted_use: PermittedUseClass = PermittedUseClass.SYNTHETIC_DEV,
    is_synthetic: bool = True,
    journey_code: str = "SYNTHETIC-MSME-REG-2026",
) -> RegulatorySourceRecord:
    return RegulatorySourceRecord(
        source_code=source_code,
        title="Synthetic Security Test Source",
        issuing_authority="RegReady Fixture Board",
        version_label=version_label,
        checksum_sha256=compute_sha256_hex(seed),
        permitted_use=permitted_use,
        review_status=SourceReviewStatus.DRAFT,
        journey_code=journey_code,
        environment_classification=env,
        is_synthetic=is_synthetic,
        created_by="22222222-2222-4222-8222-222222222222",
    )


def test_embedding_provenance_validation_rejects_missing_or_incomplete_metadata() -> None:
    repo = InMemoryDevKnowledgeRepository()
    reviewer = _principal("22222222-2222-4222-8222-222222222222", UserRole.REVIEWER)
    src = _draft_source()
    vec = [0.01] * 1536
    base_hash = compute_sha256_hex(b"clause-body")

    # 1. Missing embedding_model rejected
    bad_no_model = SourceClauseChunk(
        source_id=src.source_id,
        source_code=src.source_code,
        source_version=src.version_label,
        clause_ref="CL-1",
        page_number=1,
        clause_text="Clause body",
        clause_hash=base_hash,
        embedding=vec,
        embedding_model="",
        embedding_version="v1beta",
        embedding_dimension=1536,
    )
    with pytest.raises(DomainValidationError, match="embedding_model"):
        repo.save_source(src, chunks=[bad_no_model], principal=reviewer)

    # 2. Missing embedding_version rejected
    bad_no_ver = bad_no_model.model_copy(
        update={"embedding_model": "gemini-embedding-2", "embedding_version": None}
    )
    with pytest.raises(DomainValidationError, match="embedding_version"):
        repo.save_source(src, chunks=[bad_no_ver], principal=reviewer)

    # 3. Wrong dimension rejected (never padded/truncated)
    bad_dim = bad_no_model.model_copy(
        update={
            "embedding": [0.01] * 768,
            "embedding_model": "gemini-embedding-2",
            "embedding_version": "v1beta",
            "embedding_dimension": 768,
        }
    )
    with pytest.raises(DomainValidationError, match="1536"):
        repo.save_source(src, chunks=[bad_dim], principal=reviewer)

    # 4. Complete provenance persists cleanly
    good = SourceClauseChunk(
        source_id=src.source_id,
        source_code=src.source_code,
        source_version=src.version_label,
        clause_ref="CL-1",
        page_number=1,
        clause_text="Clause body",
        clause_hash=base_hash,
        embedding=vec,
        embedding_model="gemini-embedding-2",
        embedding_version="v1beta",
        embedding_dimension=1536,
    )
    saved = repo.save_source(src, chunks=[good], principal=reviewer)
    assert saved.source_id == src.source_id


def test_source_vault_blocks_invalid_lifecycle_self_cyclic_and_cross_env_supersession() -> None:
    reviewer = _principal("22222222-2222-4222-8222-222222222222", UserRole.REVIEWER)
    s1 = _draft_source(version_label="1.0", seed=b"s1")
    s1_rev = SourceVaultManager.review_source(source=s1, principal=reviewer, approve=True)
    # Re-reviewing non-draft source must be rejected
    with pytest.raises(DomainValidationError):
        SourceVaultManager.review_source(source=s1_rev, principal=reviewer, approve=False)

    s1_act = SourceVaultManager.activate_source(
        source=s1_rev,
        principal=reviewer,
        organizer_journey_confirmed=False,
    )

    # Self-supersession rejected
    with pytest.raises(DomainValidationError, match="Self-referencing"):
        SourceVaultManager.validate_supersession(
            new_source=s1_act,
            old_source=s1_act,
            existing_sources=[s1_act],
        )

    # Draft cannot be superseded
    s_draft = _draft_source(version_label="0.1", seed=b"sd")
    with pytest.raises(DomainValidationError, match="cannot be superseded"):
        SourceVaultManager.validate_supersession(
            new_source=_draft_source(version_label="0.2", seed=b"sd2"),
            old_source=s_draft,
            existing_sources=[s_draft],
        )

    # Cross-environment / cross-journey supersession rejected
    s_official = _draft_source(
        source_code="OFF-1",
        version_label="1.0",
        seed=b"off",
        env=SourceEnvironmentClass.OFFICIAL_PROD,
        permitted_use=PermittedUseClass.RUNTIME_DECISION,
        is_synthetic=False,
        journey_code="OFFICIAL-REG-2026",
    )
    with pytest.raises(EnvironmentIsolationError):
        SourceVaultManager.validate_supersession(
            new_source=s_official,
            old_source=s1_act,
            existing_sources=[s1_act, s_official],
        )

    # Cyclic supersession (s1 -> s2 -> s1) rejected
    s2 = _draft_source(version_label="2.0", seed=b"s2").model_copy(
        update={"superseded_source_id": s1_act.source_id}
    )
    s1_cyclic = s1_act.model_copy(update={"superseded_source_id": s2.source_id})
    with pytest.raises(DomainValidationError, match="Cyclic"):
        SourceVaultManager.validate_supersession(
            new_source=s2,
            old_source=s1_cyclic,
            existing_sources=[s1_cyclic, s2],
        )

    # External market research source cannot be activated even if reviewed
    ext = _draft_source(
        source_code="MKT-RES",
        version_label="1.0",
        seed=b"mkt",
        env=SourceEnvironmentClass.OFFICIAL_PROD,
        permitted_use=PermittedUseClass.EXTERNAL_RESEARCH_NON_RUNTIME,
        is_synthetic=False,
        journey_code="OFFICIAL-REG-2026",
    )
    ext_rev = SourceVaultManager.review_source(source=ext, principal=reviewer, approve=True)
    with pytest.raises(EnvironmentIsolationError):
        SourceVaultManager.activate_source(
            source=ext_rev,
            principal=reviewer,
            organizer_journey_confirmed=True,
        )


def test_applicant_source_visibility_hides_draft_rejected_and_research_sources() -> None:
    reset_dev_memory_repository()
    reset_dev_memory_knowledge_repository()
    signing_key = "stage-c-visibility-test-signing-key-32b"
    settings = Settings(
        _env_file=None,
        app_env="test",
        dev_repository_mode="memory",
        synthetic_fixtures_enabled=True,
        organizer_journey_confirmed=False,
        supabase_url="",
        supabase_jwt_secret=SecretStr(signing_key),
    )
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings

    app_tok = jwt.encode(
        {"sub": "11111111-1111-4111-8111-111111111111", "app_metadata": {"role": "msme_applicant"}},
        signing_key,
        algorithm="HS256",
    )
    rev_tok = jwt.encode(
        {"sub": "22222222-2222-4222-8222-222222222222", "app_metadata": {"role": "reviewer"}},
        signing_key,
        algorithm="HS256",
    )

    with TestClient(app) as tc:
        # Reviewer ingests a draft source (not yet approved/activated)
        draft_res = tc.post(
            "/api/v1/sources/ingest",
            headers={"Authorization": f"Bearer {rev_tok}"},
            data={
                "source_code": "SYN-SECRET-DRAFT",
                "title": "Unreviewed Draft Fixture",
                "issuing_authority": "Board",
                "version_label": "0.1",
                "raw_text": "SYN-CL-99: Unapproved secret draft threshold.",
                "permitted_use": "synthetic_dev",
                "is_synthetic": "true",
            },
        )
        assert draft_res.status_code == 201
        draft_id = draft_res.json()["source"]["source_id"]

        # Reviewer sees draft source; applicant NEVER sees draft or unapproved sources
        rev_list = tc.get("/api/v1/sources", headers={"Authorization": f"Bearer {rev_tok}"})
        app_list = tc.get("/api/v1/sources", headers={"Authorization": f"Bearer {app_tok}"})
        assert any(s["source_id"] == draft_id for s in rev_list.json())
        assert all(s["source_id"] != draft_id for s in app_list.json())
        assert all(s["review_status"] == "active" for s in app_list.json())

        # Direct detail access to draft source by applicant returns 404
        app_detail = tc.get(
            f"/api/v1/sources/{draft_id}",
            headers={"Authorization": f"Bearer {app_tok}"},
        )
        assert app_detail.status_code == 404


def test_postgres_knowledge_repo_binds_caller_uid_and_calls_scoped_rpc(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify every PostgresKnowledgeRepository method binds validated caller context cleanly."""
    import app.repositories.knowledge_repo as kr_mod

    observed_calls: list[tuple[str, str, list[str]]] = []

    class _FakeCursor:
        def __init__(self, calls_log: list[str]) -> None:
            self._calls_log = calls_log
            self._last_sql = ""

        def __enter__(self) -> _FakeCursor:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def execute(self, sql: str, params: object = None) -> None:
            _ = params
            self._calls_log.append(sql.strip())
            self._last_sql = sql

        def fetchall(self) -> list[dict[str, object]]:
            return []

        def fetchone(self) -> dict[str, object] | None:
            if "INSERT INTO public.regulatory_sources" in self._last_sql:
                return {
                    "id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
                    "source_code": "SYN-TEST",
                    "title": "Test",
                    "issuing_authority": "Board",
                    "jurisdiction": "India",
                    "version_label": "1.0",
                    "checksum_sha256": compute_sha256_hex(b"row"),
                    "permitted_use": "synthetic_dev",
                    "review_status": "draft",
                    "journey_code": "SYNTHETIC-MSME-REG-2026",
                    "environment_classification": "synthetic_dev",
                    "is_synthetic": True,
                    "created_at": datetime.now(UTC),
                }
            return None

    class _FakeInfo:
        transaction_status = psycopg.pq.TransactionStatus.IDLE

    class _FakeConn:
        closed = False
        info = _FakeInfo()

    @contextmanager
    def _fake_pool(settings: Settings, *, use_app_runtime: bool = True):
        assert use_app_runtime is True
        _ = settings
        yield _FakeConn()

    @contextmanager
    def _fake_rls_tx(
        conn: object,
        *,
        user_id: str,
        role_claim: str = "authenticated",
        app_role: str = "msme_applicant",
    ):
        _ = conn
        sql_list: list[str] = []
        observed_calls.append((user_id, f"{role_claim}:{app_role}", sql_list))
        yield _FakeCursor(sql_list)

    monkeypatch.setattr(kr_mod, "pooled_tls_connection", _fake_pool)
    monkeypatch.setattr(kr_mod, "least_privilege_rls_transaction", _fake_rls_tx)

    settings = Settings(_env_file=None, app_env="test")
    repo = PostgresKnowledgeRepository(settings)
    app_a = _principal("11111111-1111-4111-8111-111111111111", UserRole.MSME_APPLICANT)
    rev = _principal("22222222-2222-4222-8222-222222222222", UserRole.REVIEWER)

    # All reads and RPCs execute inside caller-bound least_privilege_rls_transaction
    repo.list_sources(principal=app_a)
    with pytest.raises(NotFoundDomainError):
        repo.get_source("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", principal=app_a)
    repo.list_clauses(principal=rev)
    repo.query_hybrid_sql(
        query="micro enterprise turnover",
        query_embedding=[0.01] * 1536,
        flt=RetrievalQueryFilter(),
        principal=app_a,
    )
    repo.flag_ruleset_source_change(
        impacted_source_id="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
        principal=rev,
    )

    # Missing principal must fail closed without touching Postgres
    with pytest.raises(UnauthorizedActionError):
        repo.list_sources(principal=None)  # type: ignore[arg-type]

    assert [c[0] for c in observed_calls] == [
        app_a.user_id,
        app_a.user_id,
        rev.user_id,
        app_a.user_id,
        rev.user_id,
    ]
    assert observed_calls[4][2] == ["SELECT public.flag_ruleset_source_impact(%s)"]
    # Verify query_hybrid_sql never executes raw set_config anonymously outside rls tx
    assert "request.jwt.claim" not in " ".join(observed_calls[0][2])


def test_cross_case_document_extraction_id_substitution_rejected() -> None:
    reset_dev_memory_repository()
    reset_dev_memory_knowledge_repository()
    signing_key = "stage-c-cross-case-doc-test-key-32b"
    settings = Settings(
        _env_file=None,
        app_env="test",
        dev_repository_mode="memory",
        supabase_url="",
        supabase_jwt_secret=SecretStr(signing_key),
    )
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings

    app_a = jwt.encode(
        {"sub": "11111111-1111-4111-8111-111111111111", "app_metadata": {"role": "msme_applicant"}},
        signing_key,
        algorithm="HS256",
    )
    app_b = jwt.encode(
        {"sub": "33333333-3333-4333-8333-333333333333", "app_metadata": {"role": "msme_applicant"}},
        signing_key,
        algorithm="HS256",
    )

    with TestClient(app) as tc:
        c_a = tc.post(
            "/api/v1/cases",
            headers={"Authorization": f"Bearer {app_a}"},
            json={"business_name": "Case A Fabrics", "preferred_language": "en-IN"},
        ).json()
        c_b = tc.post(
            "/api/v1/cases",
            headers={"Authorization": f"Bearer {app_b}"},
            json={"business_name": "Case B Metals", "preferred_language": "en-IN"},
        ).json()

        # Upload JPEG to Case A via real private-storage upload endpoint
        buf = io.BytesIO()
        Image.new("RGB", (600, 400), color="white").save(buf, format="JPEG")
        up_a = tc.post(
            f"/api/v1/cases/{c_a['case_id']}/files/upload",
            headers={"Authorization": f"Bearer {app_a}"},
            files={"file": ("doc_a.jpg", buf.getvalue(), "image/jpeg")},
            data={"document_type": "synthetic_business_registration", "expected_revision": "0"},
        )
        assert up_a.status_code == 201
        doc_a_id = up_a.json()["document"]["document_id"]

        # Applicant B cannot trigger extraction against Case B using Case A's document_id
        mismatch = tc.post(
            f"/api/v1/cases/{c_b['case_id']}/files/{doc_a_id}/extract",
            headers={"Authorization": f"Bearer {app_b}"},
        )
        assert mismatch.status_code == 404

        # Applicant B cannot download Case A's document directly either
        dl_b = tc.get(
            f"/api/v1/cases/{c_a['case_id']}/files/{doc_a_id}/download",
            headers={"Authorization": f"Bearer {app_b}"},
        )
        assert dl_b.status_code == 403


def test_pooled_connection_reuse_resets_caller_identity_between_applicants() -> None:
    """Consecutive least_privilege_rls_transaction checkouts must never retain prior JWT claims."""
    import app.db as db_mod
    from app.db import (
        close_connection_pools,
        least_privilege_rls_transaction,
        pooled_tls_connection,
    )

    close_connection_pools()
    executed_sql: list[tuple[str, object]] = []

    class _FakeCursor:
        def __enter__(self) -> _FakeCursor:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def execute(self, sql: str, params: object = None) -> None:
            executed_sql.append((sql.strip(), params))

        def fetchone(self) -> dict[str, object]:
            return {"curr": "authenticator"}

    class _FakeInfo:
        transaction_status = psycopg.pq.TransactionStatus.IDLE

    class _FakeTx:
        def __enter__(self) -> None:
            return None

        def __exit__(self, *args: object) -> None:
            return None

    class _FakeConn:
        closed = False
        autocommit = False
        info = _FakeInfo()

        def transaction(self) -> _FakeTx:
            return _FakeTx()

        def cursor(self) -> _FakeCursor:
            return _FakeCursor()

        def close(self) -> None:
            self.closed = True

    shared_conn = _FakeConn()
    orig_open = db_mod.open_tls_connection
    db_mod.open_tls_connection = lambda *a, **kw: shared_conn  # type: ignore[assignment]
    try:
        settings = Settings(
            _env_file=None,
            app_env="development",
            app_database_url=SecretStr("postgresql://regready_app_runtime:pw@host:5432/postgres"),
        )
        uid_a = "11111111-1111-4111-8111-111111111111"
        uid_b = "33333333-3333-4333-8333-333333333333"
        with pooled_tls_connection(settings, use_app_runtime=True) as conn_a:
            with least_privilege_rls_transaction(conn_a, user_id=uid_a, app_role="msme_applicant"):
                pass
        with pooled_tls_connection(settings, use_app_runtime=True) as conn_b:
            with least_privilege_rls_transaction(conn_b, user_id=uid_b, app_role="reviewer"):
                pass
    finally:
        db_mod.open_tls_connection = orig_open
        close_connection_pools()

    sub_claims = [
        p[0]
        for sql, p in executed_sql
        if "request.jwt.claim.sub" in sql and isinstance(p, tuple)
    ]
    reset_calls = [sql for sql, _ in executed_sql if sql in {"RESET ROLE", "DISCARD ALL"}]
    assert sub_claims == [uid_a, uid_b]
    assert reset_calls == ["RESET ROLE", "DISCARD ALL", "RESET ROLE", "DISCARD ALL"]


def test_postgres_repo_extraction_upsert_never_overwrites_case_or_extracted_fields() -> None:
    """Verify PostgresCaseRepository extraction ON CONFLICT SQL preserves immutable evidence."""
    import inspect

    from app.repositories.postgres_repo import PostgresCaseRepository

    src = inspect.getsource(PostgresCaseRepository._sync_children)
    ext_idx = src.index("INSERT INTO public.document_extractions")
    conflict_start = src.index("ON CONFLICT (id) DO UPDATE SET", ext_idx)
    conflict_clause = src[conflict_start : src.index('"""', conflict_start)]
    assert "case_id =" not in conflict_clause
    assert "document_id =" not in conflict_clause
    assert "extracted_text =" not in conflict_clause
    assert "extracted_fields_json =" not in conflict_clause
    assert "discrepancies_json =" not in conflict_clause
    assert "prompt_injection_flagged =" not in conflict_clause
    for col in [
        "ocr_backend_used",
        "quality_warnings_json",
        "discrepancies_json",
        "prompt_injection_flagged",
        "source_facts_json",
        "page_numbers_json",
        "bounding_boxes_json",
        "confidence_notes",
        "storage_document_id",
        "source_document_id",
        "readiness_pack_source_citations",
    ]:
        assert col in src


def test_sourcevault_explicit_insert_update_concurrency_and_rollback() -> None:
    """Verify explicit INSERT draft vs locked UPDATE transition & rollback atomicity."""
    repo = InMemoryDevKnowledgeRepository()
    rev = _principal("22222222-2222-4222-8222-222222222222", UserRole.REVIEWER)
    admin = _principal("55555555-5555-4555-8555-555555555555", UserRole.ADMIN)

    draft = _draft_source(version_label="1.0", seed=b"task1-draft")
    # Non-draft insert must fail closed
    with pytest.raises(DomainValidationError, match="draft"):
        repo.create_draft_source(
            draft.model_copy(update={"review_status": SourceReviewStatus.ACTIVE}),
            principal=rev,
        )

    created = repo.create_draft_source(draft, principal=rev)
    assert created.review_status == SourceReviewStatus.DRAFT

    reviewed = SourceVaultManager.review_source(source=created, principal=rev, approve=True)
    saved_rev = repo.transition_source_status(
        created.source_id,
        expected_previous_status=SourceReviewStatus.DRAFT,
        updated_source=reviewed,
        principal=rev,
    )
    assert saved_rev.review_status == SourceReviewStatus.REVIEWED

    # Concurrent stale transition expecting DRAFT rejects cleanly
    with pytest.raises(DomainValidationError, match="Concurrent SourceVault state conflict"):
        repo.transition_source_status(
            created.source_id,
            expected_previous_status=SourceReviewStatus.DRAFT,
            updated_source=reviewed,
            principal=rev,
        )

    activated = SourceVaultManager.activate_source(
        source=saved_rev, principal=admin, organizer_journey_confirmed=False
    )
    repo.transition_source_status(
        created.source_id,
        expected_previous_status=SourceReviewStatus.REVIEWED,
        updated_source=activated,
        principal=admin,
    )

    # Interrupted supersession rolls back completely without leaving partial reviewed successor
    s2_draft = _draft_source(version_label="2.0", seed=b"task1-s2").model_copy(
        update={"superseded_source_id": created.source_id}
    )
    repo.create_draft_source(s2_draft, principal=rev)
    s2_rev = SourceVaultManager.review_source(source=s2_draft, principal=rev, approve=True)

    orig_flag = repo.flag_ruleset_source_change
    repo.flag_ruleset_source_change = lambda **kw: (_ for _ in ()).throw(RuntimeError("Crash"))  # type: ignore[assignment]
    try:
        with pytest.raises(RuntimeError, match="Crash"):
            repo.complete_source_supersession(
                new_source_reviewed=s2_rev,
                new_source_active=None,
                old_source_superseded=activated.model_copy(
                    update={"review_status": SourceReviewStatus.SUPERSEDED}
                ),
                flag_rules=True,
                principal=admin,
            )
    finally:
        repo.flag_ruleset_source_change = orig_flag  # type: ignore[method-assign]

    assert (
        repo.get_source(created.source_id, principal=admin).review_status
        == SourceReviewStatus.ACTIVE
    )
    assert (
        repo.get_source(s2_draft.source_id, principal=admin).review_status
        == SourceReviewStatus.DRAFT
    )


def test_postgres_knowledge_repo_uses_explicit_insert_and_for_update_locking() -> None:
    """Inspect PostgresKnowledgeRepository SQL for zero ON CONFLICT lifecycle bypass."""
    import inspect

    insert_sql = PostgresKnowledgeRepository._insert_draft_source_sql()
    update_sql = PostgresKnowledgeRepository._update_source_lifecycle_sql()
    trans_src = inspect.getsource(PostgresKnowledgeRepository.transition_source_status)
    sup_src = inspect.getsource(PostgresKnowledgeRepository.complete_source_supersession)

    assert "ON CONFLICT" not in insert_sql
    assert "UPDATE public.regulatory_sources" in update_sql
    assert "AND review_status = %s" in update_sql
    assert "FOR UPDATE" in trans_src
    assert "FOR UPDATE" in sup_src
    assert "ON CONFLICT" not in sup_src
