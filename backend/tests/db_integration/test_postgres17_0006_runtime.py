"""Live integration tests executed against real PostgreSQL 17 + pgvector containers.

Requires explicit disposable DB URLs:
- TEST_PG17_FRESH_URL: fresh database after migrations 0001..0006
- TEST_PG17_FRESH_APP_URL: regready_app_runtime (NOBYPASSRLS) TLS connection for fresh DB
- TEST_PG17_UPGRADE_URL: database migrated 0001..0005 -> seeded synthetic case -> upgraded 0006

Skips cleanly in offline unit runs when TEST_PG17_FRESH_URL is unset, and fails
explicitly if configured but unreachable (never substitutes memory/mocked results).
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
import uuid
from decimal import Decimal
from pathlib import Path

import httpx
import jwt
import psycopg
import pytest
from pydantic import SecretStr

from app.core.config import Settings
from app.core.exceptions import DomainValidationError, NotFoundDomainError
from app.core.security import AuthPrincipal, UserRole
from app.db import (
    close_connection_pools,
    least_privilege_rls_transaction,
    open_tls_connection,
    pooled_tls_connection,
)
from app.modules.business_context import (
    ConfirmationStatus,
    FactUpdateInput,
    FactVerificationStatus,
)
from app.modules.doc_intel import build_synthetic_pdf_document_bytes, extract_document_intelligence
from app.modules.knowledge_engine import (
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
from app.modules.knowledge_engine.retrieval import RetrievalQueryFilter
from app.modules.readiness_pack import StructuredSourceCitation
from app.modules.synthetic_journey import build_synthetic_rule_manifest
from app.repositories import CaseDocumentRecord
from app.repositories.knowledge_repo import PostgresKnowledgeRepository
from app.repositories.postgres_repo import PostgresCaseRepository
from app.services import DeterministicCaseService
from scripts.db_migrate import discover_migrations

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_PG17_FRESH_URL"),
    reason="Disposable PostgreSQL 17 integration URLs (TEST_PG17_FRESH_URL) not configured.",
)

BACKEND_DIR = Path(__file__).resolve().parents[2]
_JWT_SECRET = "pg17-ci-integration-hs256-signing-key-32b"  # noqa: S105


def _pg_settings() -> Settings:
    fresh_admin = os.environ["TEST_PG17_FRESH_URL"]
    fresh_app = os.environ["TEST_PG17_FRESH_APP_URL"]
    sslroot = os.getenv("SUPABASE_PG_SSLROOTCERT", "")
    return Settings(
        _env_file=None,
        app_env="development",
        dev_repository_mode="disabled",
        synthetic_fixtures_enabled=True,
        organizer_journey_confirmed=False,
        allow_synthetic_rules=True,
        supabase_url="",
        dev_auth_jwt_secret=SecretStr(_JWT_SECRET),
        database_url=SecretStr(fresh_admin),
        app_database_url=SecretStr(fresh_app),
        supabase_pg_sslrootcert=sslroot,
    )


def _mint_dev_jwt(principal: AuthPrincipal) -> str:
    return jwt.encode(
        {
            "sub": principal.user_id,
            "role": "authenticated",
            "app_metadata": {"role": principal.role.value},
        },
        _JWT_SECRET,
        algorithm="HS256",
    )


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _seed_auth_users(admin_conn: psycopg.Connection[dict[str, object]]) -> dict[str, AuthPrincipal]:
    identities = {
        "applicant_a": AuthPrincipal(
            user_id="11111111-1111-4111-8111-111111111111",
            role=UserRole.MSME_APPLICANT,
        ),
        "applicant_b": AuthPrincipal(
            user_id="33333333-3333-4333-8333-333333333333",
            role=UserRole.MSME_APPLICANT,
        ),
        "reviewer_assigned": AuthPrincipal(
            user_id="22222222-2222-4222-8222-222222222222",
            role=UserRole.REVIEWER,
        ),
        "reviewer_unassigned": AuthPrincipal(
            user_id="44444444-4444-4444-8444-444444444444",
            role=UserRole.REVIEWER,
        ),
        "admin": AuthPrincipal(
            user_id="55555555-5555-4555-8555-555555555555",
            role=UserRole.ADMIN,
        ),
    }
    with admin_conn.transaction():
        with admin_conn.cursor() as cur:
            for label, pr in identities.items():
                cur.execute(
                    "INSERT INTO auth.users (id, email) "
                    "VALUES (%s, %s) ON CONFLICT (id) DO NOTHING",
                    (pr.user_id, f"{label}@synthetic.example"),
                )
                cur.execute(
                    "INSERT INTO public.user_profiles "
                    "(id, role, display_name, preferred_language) "
                    "VALUES (%s, %s, %s, 'en-IN') "
                    "ON CONFLICT (id) DO UPDATE SET role = EXCLUDED.role",
                    (pr.user_id, pr.role.value, f"CI {label}"),
                )
    return identities


def test_fresh_and_upgrade_migrations_checksums_and_tls_verify_full() -> None:
    settings = _pg_settings()
    expected_migs = {m.version: m.sha256 for m in discover_migrations()}

    # Verify fresh DB via TLS (including verify-full when SUPABASE_PG_SSLROOTCERT set)
    for is_runtime in (False, True):
        conn = open_tls_connection(settings, use_app_runtime=is_runtime)
        try:
            assert conn.pgconn.ssl_in_use is True
            with conn.cursor() as cur:
                cur.execute("SELECT current_user AS u, version() AS v")
                info = dict(cur.fetchone() or {})
                assert "PostgreSQL 17" in str(info["v"])
                if is_runtime:
                    assert info["u"] == "regready_app_runtime"
                    with pytest.raises(psycopg.Error):
                        cur.execute("SELECT * FROM public.schema_migrations")
                else:
                    cur.execute("SELECT version, checksum_sha256 FROM public.schema_migrations")
                    applied = {str(r["version"]): str(r["checksum_sha256"]) for r in cur.fetchall()}
                    assert applied == expected_migs
            conn.rollback()
        finally:
            conn.close()

    # Verify pooled identity cleanup between consecutive applicants
    close_connection_pools()
    try:
        uid_a = "11111111-1111-4111-8111-111111111111"
        uid_b = "33333333-3333-4333-8333-333333333333"
        with pooled_tls_connection(settings, use_app_runtime=True) as p1:
            with least_privilege_rls_transaction(p1, user_id=uid_a) as cur:
                cur.execute("SELECT current_setting('request.jwt.claim.sub', true) AS uid")
                assert (cur.fetchone() or {})["uid"] == uid_a
        with pooled_tls_connection(settings, use_app_runtime=True) as p2:
            with p2.cursor() as cur_idle:
                cur_idle.execute("SELECT current_setting('request.jwt.claim.sub', true) AS uid")
                assert (cur_idle.fetchone() or {})["uid"] in {None, ""}
            p2.commit()
            with least_privilege_rls_transaction(p2, user_id=uid_b) as cur:
                cur.execute("SELECT current_setting('request.jwt.claim.sub', true) AS uid")
                assert (cur.fetchone() or {})["uid"] == uid_b
    finally:
        close_connection_pools()

    # Verify upgraded 0001..0005 -> seeded -> 0006 DB
    upgrade_url = os.environ["TEST_PG17_UPGRADE_URL"]
    up_settings = settings.model_copy(update={"database_url": SecretStr(upgrade_url)})
    up_conn = open_tls_connection(up_settings, use_app_runtime=False)
    try:
        with up_conn.cursor() as cur:
            cur.execute("SELECT version, checksum_sha256 FROM public.schema_migrations")
            up_applied = {str(r["version"]): str(r["checksum_sha256"]) for r in cur.fetchall()}
            assert up_applied == expected_migs

            cur.execute(
                "SELECT count(*) AS cnt FROM public.business_cases "
                "WHERE case_code = 'SYN-UPGRADE-PRE0006'"
            )
            assert int((cur.fetchone() or {})["cnt"]) == 1

            cur.execute(
                "SELECT constraint_name FROM information_schema.table_constraints "
                "WHERE table_schema = 'public' AND constraint_name IN ("
                "'uq_documents_id_case', 'fk_document_extractions_doc_case', "
                "'fk_case_evidence_submissions_doc_case', 'fk_fact_versions_doc_case', "
                "'uq_readiness_packs_id_case')"
            )
            found_cons = {str(r["constraint_name"]) for r in cur.fetchall()}
            assert found_cons == {
                "uq_documents_id_case",
                "fk_document_extractions_doc_case",
                "fk_case_evidence_submissions_doc_case",
                "fk_fact_versions_doc_case",
                "uq_readiness_packs_id_case",
            }
        up_conn.rollback()
    finally:
        up_conn.close()


@pytest.mark.asyncio
async def test_sourcevault_lifecycle_triggers_concurrency_and_rollback_pg17() -> None:
    settings = _pg_settings()
    admin_conn = open_tls_connection(settings, use_app_runtime=False)
    try:
        users = _seed_auth_users(admin_conn)
    finally:
        admin_conn.close()

    repo = PostgresKnowledgeRepository(settings)
    rev1 = users["reviewer_assigned"]
    app_a = users["applicant_a"]
    admin = users["admin"]

    parsed_pdf = await parse_pdf_document(build_synthetic_regulatory_pdf_bytes())
    src_v1 = RegulatorySourceRecord(
        source_code=f"SYN-PG17-{uuid.uuid4().hex[:6]}",
        title="PG17 Real Lifecycle Fixture",
        issuing_authority="RegReady Test Board",
        version_label="1.0.0-pg17",
        checksum_sha256=compute_sha256_hex(b"pg17-v1"),
        permitted_use=PermittedUseClass.SYNTHETIC_DEV,
        review_status=SourceReviewStatus.DRAFT,
        journey_code="SYNTHETIC-MSME-REG-2026",
        environment_classification=SourceEnvironmentClass.SYNTHETIC_DEV,
        is_synthetic=True,
        created_by=rev1.user_id,
    )
    chunks_v1 = chunk_regulatory_document(pages=parsed_pdf.pages, source=src_v1)
    dim_vec = [0.0] * 1536
    dim_vec[0] = 1.0
    for ch in chunks_v1:
        ch.embedding = list(dim_vec)
        ch.embedding_model = "gemini-embedding-2"
        ch.embedding_version = "v1beta"
        ch.embedding_dimension = 1536

    # 1. Applicant cannot create draft source (RLS denied)
    with pytest.raises(psycopg.Error):
        repo.create_draft_source(
            src_v1.model_copy(update={"created_by": app_a.user_id}),
            chunks=chunks_v1,
            principal=app_a,
        )

    # 2. Direct non-draft insert fails PostgreSQL BEFORE INSERT trigger
    rt_conn = open_tls_connection(settings, use_app_runtime=True)
    try:
        with pytest.raises(psycopg.Error, match="draft"):
            with least_privilege_rls_transaction(
                rt_conn, user_id=rev1.user_id, app_role=rev1.role.value
            ) as cur:
                cur.execute(
                    repo._insert_draft_source_sql(),
                    repo._source_params(
                        src_v1.model_copy(update={"review_status": SourceReviewStatus.ACTIVE})
                    ),
                )
    finally:
        rt_conn.close()

    # 3. Valid explicit INSERT in draft status succeeds cleanly
    saved_draft = repo.create_draft_source(src_v1, chunks=chunks_v1, principal=rev1)
    assert saved_draft.review_status == SourceReviewStatus.DRAFT

    # 4. Null-provenance embedding bypass rejected by PostgreSQL CHECK constraint
    rt_conn = open_tls_connection(settings, use_app_runtime=True)
    try:
        with pytest.raises(psycopg.Error, match="chk_source_clauses_embedding_provenance"):
            with least_privilege_rls_transaction(
                rt_conn, user_id=rev1.user_id, app_role=rev1.role.value
            ) as cur:
                cur.execute(
                    repo._insert_clause_sql(),
                    (
                        str(uuid.uuid4()),
                        saved_draft.source_id,
                        "CL-BAD-PROV",
                        "Bad",
                        "Bad embedding provenance",
                        compute_sha256_hex(b"bad-prov"),
                        "{}",
                        "[" + ",".join(["0.0"] * 1536) + "]",
                        1,
                        None,
                        "section",
                        "gemini-embedding-2",
                        None,
                        1536,
                        compute_sha256_hex(b"bad-prov"),
                    ),
                )
    finally:
        rt_conn.close()

    # 5. Spoofed reviewed_by blocked by enforce_regulatory_source_governance trigger
    spoofed_rev = SourceVaultManager.review_source(
        source=saved_draft, principal=rev1, approve=True, review_notes="Spoof"
    ).model_copy(update={"reviewed_by": admin.user_id})
    with pytest.raises(psycopg.Error, match="reviewed_by"):
        repo.transition_source_status(
            saved_draft.source_id,
            expected_previous_status=SourceReviewStatus.DRAFT,
            updated_source=spoofed_rev,
            principal=rev1,
        )

    # 6. Legitimate review (draft -> reviewed) via explicit UPDATE succeeds
    reviewed = SourceVaultManager.review_source(
        source=saved_draft, principal=rev1, approve=True, review_notes="Reviewed PG17"
    )
    saved_rev = repo.transition_source_status(
        saved_draft.source_id,
        expected_previous_status=SourceReviewStatus.DRAFT,
        updated_source=reviewed,
        principal=rev1,
    )
    assert saved_rev.review_status == SourceReviewStatus.REVIEWED

    # 7. Concurrent stale transition (expecting DRAFT on REVIEWED row) rejected cleanly
    with pytest.raises(DomainValidationError, match="Expected source"):
        repo.transition_source_status(
            saved_draft.source_id,
            expected_previous_status=SourceReviewStatus.DRAFT,
            updated_source=reviewed,
            principal=rev1,
        )

    # 8. Legitimate activation (reviewed -> active) via explicit UPDATE succeeds
    activated = SourceVaultManager.activate_source(
        source=saved_rev, principal=admin, organizer_journey_confirmed=False
    )
    saved_act = repo.transition_source_status(
        saved_draft.source_id,
        expected_previous_status=SourceReviewStatus.REVIEWED,
        updated_source=activated,
        principal=admin,
    )
    assert saved_act.review_status == SourceReviewStatus.ACTIVE

    # 9. Non-draft clause modification and DELETE are rejected by triggers
    rt_conn = open_tls_connection(settings, use_app_runtime=True)
    try:
        with pytest.raises(psycopg.Error, match="draft"):
            with least_privilege_rls_transaction(
                rt_conn, user_id=admin.user_id, app_role=admin.role.value
            ) as cur:
                cur.execute(
                    repo._insert_clause_sql(),
                    (
                        str(uuid.uuid4()),
                        saved_act.source_id,
                        "CL-POST-ACT",
                        "Late",
                        "Cannot insert after activation",
                        compute_sha256_hex(b"late"),
                        "{}",
                        None,
                        1,
                        None,
                        "section",
                        None,
                        None,
                        None,
                        None,
                    ),
                )
        with pytest.raises(psycopg.Error, match="permission denied"):
            with least_privilege_rls_transaction(
                rt_conn, user_id=admin.user_id, app_role=admin.role.value
            ) as cur:
                cur.execute(
                    "DELETE FROM public.regulatory_sources WHERE id = %s",
                    (saved_act.source_id,),
                )
    finally:
        rt_conn.close()

    # Even table owner / postgres triggers reject source deletion
    del_admin = open_tls_connection(settings, use_app_runtime=False)
    try:
        with pytest.raises(psycopg.Error, match="cannot be deleted"):
            with del_admin.transaction():
                with del_admin.cursor() as cur:
                    cur.execute(
                        "DELETE FROM public.regulatory_sources WHERE id = %s",
                        (saved_act.source_id,),
                    )
    finally:
        del_admin.close()

    # 10. Separate draft -> rejected lifecycle path
    rej_draft = repo.create_draft_source(
        RegulatorySourceRecord(
            source_code=f"SYN-REJ-{uuid.uuid4().hex[:6]}",
            title="Rejected Fixture",
            issuing_authority="Board",
            version_label="0.1",
            checksum_sha256=compute_sha256_hex(b"rej-pg17"),
            permitted_use=PermittedUseClass.SYNTHETIC_DEV,
            review_status=SourceReviewStatus.DRAFT,
            journey_code="SYNTHETIC-MSME-REG-2026",
            environment_classification=SourceEnvironmentClass.SYNTHETIC_DEV,
            is_synthetic=True,
            created_by=rev1.user_id,
        ),
        principal=rev1,
    )
    rej_obj = SourceVaultManager.review_source(
        source=rej_draft, principal=rev1, approve=False, review_notes="Outdated text"
    )
    saved_rej = repo.transition_source_status(
        rej_draft.source_id,
        expected_previous_status=SourceReviewStatus.DRAFT,
        updated_source=rej_obj,
        principal=rev1,
    )
    assert saved_rej.review_status == SourceReviewStatus.REJECTED

    # 11. Transaction rollback leaves DB clean without phantom updates
    rt_conn = open_tls_connection(settings, use_app_runtime=True)
    try:
        try:
            with least_privilege_rls_transaction(
                rt_conn, user_id=admin.user_id, app_role=admin.role.value
            ) as cur:
                cur.execute(
                    "UPDATE public.regulatory_sources "
                    "SET review_status = 'superseded' WHERE id = %s",
                    (saved_act.source_id,),
                )
                raise RuntimeError("Simulated mid-transaction crash")
        except RuntimeError:
            pass
    finally:
        rt_conn.close()

    reloaded = repo.get_source(saved_act.source_id, principal=admin)
    assert reloaded.review_status == SourceReviewStatus.ACTIVE
    close_connection_pools()


@pytest.mark.asyncio
async def test_docintel_composite_fk_rls_citations_atomic_invalidation_and_restart_pg17() -> None:
    settings = _pg_settings()
    admin_conn = open_tls_connection(settings, use_app_runtime=False)
    try:
        users = _seed_auth_users(admin_conn)
    finally:
        admin_conn.close()

    case_repo = PostgresCaseRepository(settings)
    know_repo = PostgresKnowledgeRepository(settings)
    case_svc = DeterministicCaseService(repo=case_repo, settings=settings)

    app_a = users["applicant_a"]
    app_b = users["applicant_b"]
    rev_ok = users["reviewer_assigned"]
    rev_no = users["reviewer_unassigned"]
    admin = users["admin"]

    # Create active source S1 in DB with real SYN-CL-02 clause
    s1_draft = RegulatorySourceRecord(
        source_code="SYNTHETIC-MSME-REG-2026",
        title="Synthetic Citation Source S1",
        issuing_authority="RegReady Fixture Board",
        version_label=f"1.0.{uuid.uuid4().hex[:4]}",
        checksum_sha256=compute_sha256_hex(f"s1-{uuid.uuid4()}".encode()),
        permitted_use=PermittedUseClass.SYNTHETIC_DEV,
        review_status=SourceReviewStatus.DRAFT,
        journey_code="SYNTHETIC-MSME-REG-2026",
        environment_classification=SourceEnvironmentClass.SYNTHETIC_DEV,
        is_synthetic=True,
        created_by=rev_ok.user_id,
    )
    cl_text = (
        "Units with annual turnover not exceeding INR 50 lakh qualify for micro exempt filing."
    )
    s1_vec = [0.0] * 1536
    s1_vec[0] = 1.0
    s1_clause_ref = f"SYN-CL-ISO-{uuid.uuid4().hex[:6].upper()}"
    s1_chunk = SourceClauseChunk(
        source_id=s1_draft.source_id,
        source_code=s1_draft.source_code,
        source_version=s1_draft.version_label,
        clause_ref=s1_clause_ref,
        section_title="Turnover Limit",
        page_number=1,
        clause_text=cl_text,
        clause_hash=compute_sha256_hex(cl_text.encode()),
        embedding=s1_vec,
        embedding_model="gemini-embedding-2",
        embedding_version="v1beta",
        embedding_dimension=1536,
    )
    know_repo.create_draft_source(s1_draft, chunks=[s1_chunk], principal=rev_ok)
    s1_rev = SourceVaultManager.review_source(source=s1_draft, principal=rev_ok, approve=True)
    know_repo.transition_source_status(
        s1_draft.source_id,
        expected_previous_status=SourceReviewStatus.DRAFT,
        updated_source=s1_rev,
        principal=rev_ok,
    )
    s1_act = SourceVaultManager.activate_source(
        source=s1_rev, principal=admin, organizer_journey_confirmed=False
    )
    know_repo.transition_source_status(
        s1_draft.source_id,
        expected_previous_status=SourceReviewStatus.REVIEWED,
        updated_source=s1_act,
        principal=admin,
    )

    # Create Case A (escalated scenario SCN-05) & Case B in real PostgreSQL
    agg_a = case_svc.instantiate_synthetic_scenario(
        scenario_id="SCN-05-AMBIGUOUS-CONDITION",
        principal=app_a,
        apply_follow_up=True,
    )
    agg_b = case_svc.create_case(principal=app_b, business_name="PG17 Case B Metals")

    doc_bytes = build_synthetic_pdf_document_bytes(
        [
            "SYNTHETIC TURNOVER LEDGER",
            "Annual Turnover: INR 4200000.00",
            "Employee Count: 8",
        ]
    )
    doc_a = CaseDocumentRecord(
        document_id=str(uuid.uuid4()),
        case_id=agg_a.case_id,
        uploaded_by=app_a.user_id,
        document_type="synthetic_turnover_ledger",
        original_filename="ledger.pdf",
        mime_type="application/pdf",
        file_size_bytes=len(doc_bytes),
        storage_bucket="msme-documents",
        storage_object_path=f"{app_a.user_id}/{agg_a.case_id}/{uuid.uuid4()}/ledger.pdf",
        sha256_hash=compute_sha256_hex(doc_bytes),
        intake_status="extracted_pending_review",
    )
    manifest = build_synthetic_rule_manifest()
    ext_a = await extract_document_intelligence(
        case_id=agg_a.case_id,
        document_id=doc_a.document_id,
        document_type=doc_a.document_type,
        mime_type=doc_a.mime_type,
        content=doc_bytes,
        manifest=manifest,
        existing_facts=agg_a.facts,
    )
    doc_a.page_count = ext_a.quality.page_count
    doc_a.is_scanned = ext_a.quality.is_scanned
    agg_a.documents.append(doc_a)
    agg_a.document_extractions.append(ext_a)
    agg_a.evidence_items[0].storage_document_id = doc_a.document_id
    agg_a.case_revision += 1
    agg_a = case_repo.save_case_with_revision_check(
        agg_a, expected_revision=agg_a.case_revision - 1, principal=app_a
    )

    # Raw doc:<document_id> without registered evidence_id is rejected
    with pytest.raises(DomainValidationError, match="does not exist"):
        case_svc.update_fact(
            case_id=agg_a.case_id,
            principal=app_a,
            expected_revision=agg_a.case_revision,
            update=FactUpdateInput(
                fact_key="annual_turnover_inr",
                value="4200000.00",
                source_evidence_ref=f"doc:{doc_a.document_id}",
                source_type="document",
                confirmation_status=ConfirmationStatus.CONFIRMED,
                verification_status=FactVerificationStatus.EVIDENCE_SUPPORTED,
            ),
        )

    # Cross-case storage_document_id cannot be linked during evidence registration
    with pytest.raises(DomainValidationError, match="does not belong"):
        case_svc.register_evidence(
            case_id=agg_b.case_id,
            principal=app_b,
            expected_revision=agg_b.case_revision,
            evidence_type="synthetic_turnover_ledger",
            title="Forged cross-case doc",
            evidence_id="ev-forged-b",
            storage_document_id=doc_a.document_id,
        )

    # Established doc:<evidence_id> resolves storage_document_id into source_document_id
    ev_a_id = agg_a.evidence_items[0].evidence_id
    agg_a = case_svc.update_fact(
        case_id=agg_a.case_id,
        principal=app_a,
        expected_revision=agg_a.case_revision,
        update=FactUpdateInput(
            fact_key="annual_turnover_inr",
            value="4200000.00",
            source_evidence_ref=f"doc:{ev_a_id}",
            source_type="document",
            confirmation_status=ConfirmationStatus.CONFIRMED,
            verification_status=FactVerificationStatus.EVIDENCE_SUPPORTED,
        ),
    )
    if str(agg_a.packs[-1].status) != "current":
        agg_a = case_svc.evaluate_case(
            case_id=agg_a.case_id,
            principal=app_a,
            expected_revision=agg_a.case_revision,
        )
    agg_a.packs[-1].cited_sources.append(
        StructuredSourceCitation(
            source_id=s1_act.source_id,
            clause_id=s1_chunk.clause_id,
            source_code=s1_act.source_code,
            source_version=s1_act.version_label,
            clause_ref=s1_clause_ref,
        )
    )
    agg_a.case_revision += 1
    agg_a = case_repo.save_case_with_revision_check(
        agg_a, expected_revision=agg_a.case_revision - 1, principal=app_a
    )
    pack_a = agg_a.packs[-1]
    assert str(pack_a.status) == "current"
    cur_ver = agg_a.facts["annual_turnover_inr"].current_version()
    assert cur_ver is not None and cur_ver.source_document_id == doc_a.document_id
    assert agg_a.evidence_items[0].storage_document_id == doc_a.document_id

    # Admin assigns rev_ok; rev_no stays unassigned
    case_svc.assign_escalation_reviewer(
        case_id=agg_a.case_id, principal=admin, assigned_reviewer_id=rev_ok.user_id
    )

    rt_conn = open_tls_connection(settings, use_app_runtime=True)
    try:
        # A. Composite FK rejects mismatched (document_id, case_id) across all 3 child tables
        with pytest.raises(psycopg.Error, match="fk_document_extractions_doc_case"):
            with least_privilege_rls_transaction(
                rt_conn, user_id=app_b.user_id, app_role=app_b.role.value
            ) as cur:
                cur.execute(
                    "INSERT INTO public.document_extractions "
                    "(id, document_id, case_id, extractor_provider) "
                    "VALUES (%s, %s, %s, 'forged')",
                    (str(uuid.uuid4()), doc_a.document_id, agg_b.case_id),
                )

        with pytest.raises(psycopg.Error, match="fk_case_evidence_submissions_doc_case"):
            with least_privilege_rls_transaction(
                rt_conn, user_id=app_b.user_id, app_role=app_b.role.value
            ) as cur:
                cur.execute(
                    "INSERT INTO public.case_evidence_submissions "
                    "(id, case_id, evidence_key, evidence_type, title, status, "
                    "storage_document_id) "
                    "VALUES (%s, %s, 'forged-ev', 'synthetic_turnover_ledger', "
                    "'x', 'verified', %s)",
                    (str(uuid.uuid4()), agg_b.case_id, doc_a.document_id),
                )

        with pytest.raises(psycopg.Error, match="fk_fact_versions_doc_case"):
            b_fact_id = str(uuid.uuid4())
            with least_privilege_rls_transaction(
                rt_conn, user_id=app_b.user_id, app_role=app_b.role.value
            ) as cur:
                cur.execute(
                    "INSERT INTO public.business_facts (id, case_id, fact_key, data_type) "
                    "VALUES (%s, %s, 'annual_turnover_inr', 'decimal_inr')",
                    (b_fact_id, agg_b.case_id),
                )
                cur.execute(
                    "INSERT INTO public.business_fact_versions "
                    "(id, fact_id, case_id, version_no, fact_value_json, value_type, "
                    "source_type, source_document_id, verification_status, confirmation_status) "
                    "VALUES (%s, %s, %s, 1, '{\"value\":\"1.00\"}'::jsonb, 'decimal_inr', "
                    "'document', %s, 'evidence_supported', 'confirmed')",
                    (str(uuid.uuid4()), b_fact_id, agg_b.case_id, doc_a.document_id),
                )

        # B. Reviewer CANNOT update rulesets table directly (admin-only UPDATE RLS)
        with least_privilege_rls_transaction(
            rt_conn, user_id=rev_ok.user_id, app_role=rev_ok.role.value
        ) as cur:
            cur.execute(
                "UPDATE public.rulesets SET rule_manifest_json = '{\"hacked\":true}'::jsonb "
                "WHERE ruleset_code = 'RULESET-SYN-2026'"
            )
            assert cur.rowcount == 0

        # C. Unassigned reviewer sees 0 rows in Case A documents/extractions;
        #    Assigned reviewer cannot alter extracted_text or spoof reviewed_by,
        #    and CAN update reviewed_status + confidence_notes using own auth.uid()
        with least_privilege_rls_transaction(
            rt_conn, user_id=rev_no.user_id, app_role=rev_no.role.value
        ) as cur:
            cur.execute(
                "SELECT count(*) AS cnt FROM public.document_extractions WHERE id = %s",
                (ext_a.extraction_id,),
            )
            assert int((cur.fetchone() or {})["cnt"]) == 0

        with pytest.raises(psycopg.Error, match="Original extracted document evidence"):
            with least_privilege_rls_transaction(
                rt_conn, user_id=rev_ok.user_id, app_role=rev_ok.role.value
            ) as cur:
                cur.execute(
                    "UPDATE public.document_extractions "
                    "SET extracted_text = 'tampered' WHERE id = %s",
                    (ext_a.extraction_id,),
                )

        with pytest.raises(psycopg.Error, match="authenticated reviewer identity"):
            with least_privilege_rls_transaction(
                rt_conn, user_id=rev_ok.user_id, app_role=rev_ok.role.value
            ) as cur:
                cur.execute(
                    "UPDATE public.document_extractions "
                    "SET reviewed_status = 'accepted', reviewed_by = %s WHERE id = %s",
                    (admin.user_id, ext_a.extraction_id),
                )

        with least_privilege_rls_transaction(
            rt_conn, user_id=rev_ok.user_id, app_role=rev_ok.role.value
        ) as cur:
            cur.execute(
                "UPDATE public.document_extractions "
                "SET reviewed_status = 'accepted', reviewed_by = %s, "
                "confidence_notes = 'Reviewer checked' "
                "WHERE id = %s",
                (rev_ok.user_id, ext_a.extraction_id),
            )
            assert cur.rowcount == 1
    finally:
        rt_conn.close()

    # D. Historical source access + atomic supersession + pack invalidation
    s2_draft = RegulatorySourceRecord(
        source_code=s1_act.source_code,
        title=s1_act.title,
        issuing_authority=s1_act.issuing_authority,
        version_label=f"2.0.{uuid.uuid4().hex[:4]}",
        checksum_sha256=compute_sha256_hex(f"s2-{uuid.uuid4()}".encode()),
        permitted_use=PermittedUseClass.SYNTHETIC_DEV,
        review_status=SourceReviewStatus.DRAFT,
        journey_code="SYNTHETIC-MSME-REG-2026",
        environment_classification=SourceEnvironmentClass.SYNTHETIC_DEV,
        is_synthetic=True,
        superseded_source_id=s1_act.source_id,
        created_by=rev_ok.user_id,
    )
    know_repo.create_draft_source(
        s2_draft,
        chunks=[
            s1_chunk.model_copy(
                update={
                    "clause_id": str(uuid.uuid4()),
                    "source_id": s2_draft.source_id,
                    "source_version": s2_draft.version_label,
                }
            )
        ],
        principal=rev_ok,
    )
    s2_rev = know_repo.transition_source_status(
        s2_draft.source_id,
        expected_previous_status=SourceReviewStatus.DRAFT,
        updated_source=SourceVaultManager.review_source(
            source=s2_draft, principal=rev_ok, approve=True
        ),
        principal=rev_ok,
    )
    s2_act = SourceVaultManager.activate_source(
        source=s2_rev, principal=admin, organizer_journey_confirmed=False
    )

    # 1. Direct unauthorized SQL checksum_sha256 UPDATE blocked by DB trigger
    rt_imm = open_tls_connection(settings, use_app_runtime=True)
    try:
        with pytest.raises(psycopg.Error, match="immutable"):
            with least_privilege_rls_transaction(
                rt_imm, user_id=admin.user_id, app_role=admin.role.value
            ) as cur:
                cur.execute(
                    "UPDATE public.regulatory_sources SET checksum_sha256 = %s WHERE id = %s",
                    ("f" * 64, s1_act.source_id),
                )
    finally:
        rt_imm.close()

    # 2. Repository boundary rejects altered immutable source fields before UPDATE
    with pytest.raises(DomainValidationError, match="Immutable"):
        know_repo.complete_source_supersession(
            new_source_reviewed=s2_rev,
            new_source_active=s2_act,
            old_source_superseded=s1_act.model_copy(
                update={
                    "review_status": SourceReviewStatus.SUPERSEDED,
                    "checksum_sha256": "f" * 64,
                }
            ),
            flag_rules=True,
            principal=admin,
        )

    # 3. Deterministic post-activation failure inside supersession rolls back ALL 5 effects:
    #    successor activation, prior source state, ruleset flag, pack status, and audit logs
    adm_cnt_conn = open_tls_connection(settings, use_app_runtime=False)
    try:
        with adm_cnt_conn.cursor() as cur:
            cur.execute("SELECT count(*) AS cnt FROM public.audit_logs")
            audit_before = int((cur.fetchone() or {})["cnt"])
            cur.execute(
                "SELECT source_change_review_required, impacted_by_source_id "
                "FROM public.rulesets WHERE journey_code = 'SYNTHETIC-MSME-REG-2026' LIMIT 1"
            )
            rs_before = dict(cur.fetchone() or {})
            assert bool(rs_before["source_change_review_required"]) is False
        adm_cnt_conn.rollback()
    finally:
        adm_cnt_conn.close()

    def _fail_pre_commit() -> None:
        raise RuntimeError("Simulated deterministic post-activation crash")

    know_repo._pre_commit_test_hook = _fail_pre_commit
    try:
        with pytest.raises(RuntimeError, match="post-activation crash"):
            know_repo.complete_source_supersession(
                new_source_reviewed=s2_rev,
                new_source_active=s2_act,
                old_source_superseded=s1_act.model_copy(
                    update={"review_status": SourceReviewStatus.SUPERSEDED}
                ),
                flag_rules=True,
                principal=admin,
            )
    finally:
        know_repo._pre_commit_test_hook = None

    assert know_repo.get_source(s1_act.source_id, principal=admin).review_status == (
        SourceReviewStatus.ACTIVE
    )
    assert know_repo.get_source(s2_draft.source_id, principal=admin).review_status == (
        SourceReviewStatus.REVIEWED
    )
    rt_check = open_tls_connection(settings, use_app_runtime=True)
    try:
        with least_privilege_rls_transaction(
            rt_check, user_id=app_a.user_id, app_role=app_a.role.value
        ) as cur:
            cur.execute(
                "SELECT status FROM public.readiness_packs WHERE id = %s",
                (pack_a.pack_id,),
            )
            assert (cur.fetchone() or {})["status"] == "current"
    finally:
        rt_check.close()
    adm_verify_conn = open_tls_connection(settings, use_app_runtime=False)
    try:
        with adm_verify_conn.cursor() as cur:
            cur.execute("SELECT count(*) AS cnt FROM public.audit_logs")
            assert int((cur.fetchone() or {})["cnt"]) == audit_before
            cur.execute(
                "SELECT source_change_review_required, impacted_by_source_id "
                "FROM public.rulesets WHERE journey_code = 'SYNTHETIC-MSME-REG-2026' LIMIT 1"
            )
            rs_after_rb = dict(cur.fetchone() or {})
            assert bool(rs_after_rb["source_change_review_required"]) is False
            assert rs_after_rb["impacted_by_source_id"] is None
        adm_verify_conn.rollback()
    finally:
        adm_verify_conn.close()

    old_sup, new_sup_act = know_repo.complete_source_supersession(
        new_source_reviewed=s2_rev,
        new_source_active=s2_act,
        old_source_superseded=s1_act.model_copy(
            update={"review_status": SourceReviewStatus.SUPERSEDED}
        ),
        flag_rules=True,
        principal=admin,
    )
    assert old_sup.review_status == SourceReviewStatus.SUPERSEDED
    assert new_sup_act.review_status == SourceReviewStatus.ACTIVE

    # Atomic SQL invalidation marks pack_a invalidated directly inside DB before hydration
    rt_check2 = open_tls_connection(settings, use_app_runtime=True)
    try:
        with least_privilege_rls_transaction(
            rt_check2, user_id=app_a.user_id, app_role=app_a.role.value
        ) as cur:
            cur.execute(
                "SELECT status, invalidated_at, invalidated_reason "
                "FROM public.readiness_packs WHERE id = %s",
                (pack_a.pack_id,),
            )
            pack_row = cur.fetchone() or {}
            assert pack_row["status"] == "invalidated"
            assert pack_row["invalidated_at"] is not None
            assert "source" in str(pack_row["invalidated_reason"]).lower()
    finally:
        rt_check2.close()

    # Applicant A (exact row in readiness_pack_source_citations) CAN read superseded s1;
    # Applicant B (no citation link) CANNOT!
    assert know_repo.get_source(s1_act.source_id, principal=app_a).source_id == s1_act.source_id
    with pytest.raises(NotFoundDomainError):
        know_repo.get_source(s1_act.source_id, principal=app_b)

    # E. Hybrid SQL query under Applicant A returns active S2 only
    ret = know_repo.query_hybrid_sql(
        query="annual turnover 50 lakh micro exempt filing",
        query_embedding=s1_vec,
        flt=RetrievalQueryFilter(
            journey_code="SYNTHETIC-MSME-REG-2026",
            environment_classification=SourceEnvironmentClass.SYNTHETIC_DEV,
        ),
        principal=app_a,
    )
    assert not ret.abstained
    assert all(item.source.review_status == SourceReviewStatus.ACTIVE for item in ret.results)

    # F. Real HTTP Uvicorn Server Restart Survival Test
    port = _find_free_port()
    base_api = f"http://127.0.0.1:{port}/api/v1"
    env_vars = os.environ.copy()
    env_vars["DEV_REPOSITORY_MODE"] = "disabled"
    env_vars["DATABASE_URL"] = os.environ["TEST_PG17_FRESH_URL"]
    env_vars["APP_DATABASE_URL"] = os.environ["TEST_PG17_FRESH_APP_URL"]
    env_vars["DEV_AUTH_JWT_SECRET"] = _JWT_SECRET
    env_vars["SUPABASE_URL"] = ""

    def _start_uvicorn() -> subprocess.Popen[str]:
        proc = subprocess.Popen(  # noqa: S603
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
            ],
            cwd=str(BACKEND_DIR),
            env=env_vars,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        deadline = time.time() + 20.0
        while time.time() < deadline:
            try:
                if httpx.get(f"{base_api}/health", timeout=1.0).status_code == 200:
                    return proc
            except Exception:
                time.sleep(0.25)
        proc.terminate()
        raise RuntimeError("Uvicorn server failed to boot against PG17.")

    tok_a = _mint_dev_jwt(app_a)
    tok_b = _mint_dev_jwt(app_b)
    srv = _start_uvicorn()
    try:
        with httpx.Client(timeout=20.0) as client:
            r_a = client.get(
                f"{base_api}/cases/{agg_a.case_id}",
                headers={"Authorization": f"Bearer {tok_a}"},
            )
            assert r_a.status_code == 200, r_a.text
            body = r_a.json()
            assert all(p["status"] == "invalidated" for p in body["packs"])
            ext_http = body["document_extractions"][-1]
            assert ext_http["reviewed_status"] == "accepted"
            assert ext_http["confidence_notes"] == "Reviewer checked"
            assert ext_http["extracted_text"]
            assert len(ext_http["source_facts"]) >= 1
            assert len(ext_http["page_numbers"]) >= 1
            assert body["evidence_items"][0]["storage_document_id"] == doc_a.document_id
            assert (
                Decimal(body["facts"]["annual_turnover_inr"]["versions"][-1]["normalized_value"])
                == Decimal("4200000.00")
            )
            assert (
                body["facts"]["annual_turnover_inr"]["versions"][-1]["source_document_id"]
                == doc_a.document_id
            )
            # Cross-user HTTP isolation against PostgreSQL
            r_b = client.get(
                f"{base_api}/cases/{agg_a.case_id}",
                headers={"Authorization": f"Bearer {tok_b}"},
            )
            assert r_b.status_code in {403, 404}
    finally:
        srv.terminate()
        srv.wait(timeout=10)
    close_connection_pools()
