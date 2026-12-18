"""PostgreSQL 17 CI verification of Migration 0008 least-privilege auth.uid() compatibility.

Verifies under managed-Supabase-equivalent auth schema permissions where
regready_app_runtime does NOT inherit USAGE ON SCHEMA auth through PUBLIC.
"""

from __future__ import annotations

import os
import uuid

import psycopg
import pytest
from pydantic import SecretStr

from app.core.exceptions import DomainValidationError, NotFoundDomainError
from app.modules.doc_intel import build_synthetic_pdf_document_bytes, extract_document_intelligence
from app.modules.knowledge_engine import (
    PermittedUseClass,
    RegulatorySourceRecord,
    SourceEnvironmentClass,
    SourceReviewStatus,
    SourceVaultManager,
    build_synthetic_regulatory_pdf_bytes,
    chunk_regulatory_document,
    compute_sha256_hex,
    parse_pdf_document,
)
from app.modules.synthetic_journey import build_synthetic_rule_manifest
from app.repositories.knowledge_repo import PostgresKnowledgeRepository
from app.repositories.postgres_repo import PostgresCaseRepository
from app.services import DeterministicCaseService
from scripts.db_migrate import discover_migrations
from tests.db_integration.test_postgres17_0006_runtime import _pg_settings, _seed_auth_users

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_PG17_FRESH_URL"),
    reason="Disposable PostgreSQL 17 integration URLs (TEST_PG17_FRESH_URL) not configured.",
)


def test_migration_0008_auth_boundary_privileges_and_checksums_pg17() -> None:
    """Verify regready_app_runtime lacks auth schema USAGE/auth.users while triggers work."""
    settings = _pg_settings()
    expected_migs = {m.version: m.sha256 for m in discover_migrations()}
    assert "0008" in expected_migs

    for db_url in (os.environ["TEST_PG17_FRESH_URL"], os.environ["TEST_PG17_UPGRADE_URL"]):
        adm = open_tls_connection_for_url(settings, db_url)
        try:
            with adm.cursor() as cur:
                cur.execute("SELECT version, checksum_sha256 FROM public.schema_migrations")
                applied = {str(r["version"]): str(r["checksum_sha256"]) for r in cur.fetchall()}
                assert applied == expected_migs

                cur.execute(
                    """
                    SELECT
                        has_schema_privilege(
                            'regready_app_runtime', 'auth', 'USAGE'
                        ) AS rt_auth_schema,
                        has_schema_privilege(
                            'public', 'auth', 'USAGE'
                        ) AS pub_auth_schema,
                        has_function_privilege(
                            'public', 'public.current_auth_uid()', 'EXECUTE'
                        ) AS pub_exec,
                        has_function_privilege(
                            'anon', 'public.current_auth_uid()', 'EXECUTE'
                        ) AS anon_exec,
                        has_function_privilege(
                            'authenticated', 'public.current_auth_uid()', 'EXECUTE'
                        ) AS auth_exec,
                        has_function_privilege(
                            'regready_app_runtime', 'public.current_auth_uid()', 'EXECUTE'
                        ) AS rt_exec,
                        pg_get_functiondef('public.current_auth_uid()'::regprocedure) AS fn_def
                    """
                )
                row = dict(cur.fetchone() or {})
                assert row["rt_auth_schema"] is False
                assert row["pub_auth_schema"] is False
                assert row["pub_exec"] is False
                assert row["anon_exec"] is False
                assert row["auth_exec"] is False
                assert row["rt_exec"] is True
                fn_def = str(row["fn_def"]).lower()
                assert "security definer" in fn_def
                assert "auth.uid()" in fn_def
                assert "auth.users" not in fn_def
            adm.rollback()
        finally:
            adm.close()

    # Runtime role MUST be blocked from reading auth.users or calling auth.uid() directly
    from app.db import least_privilege_rls_transaction, open_tls_connection

    rt_conn = open_tls_connection(settings, use_app_runtime=True)
    try:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with least_privilege_rls_transaction(
                rt_conn, user_id=str(uuid.uuid4()), app_role="admin"
            ) as cur:
                cur.execute("SELECT id FROM auth.users LIMIT 1")

        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with least_privilege_rls_transaction(
                rt_conn, user_id=str(uuid.uuid4()), app_role="admin"
            ) as cur:
                cur.execute("SELECT auth.uid()")
    finally:
        rt_conn.close()


def open_tls_connection_for_url(settings, db_url: str):  # type: ignore[no-untyped-def]
    from app.db import open_tls_connection

    return open_tls_connection(settings.model_copy(update={"database_url": SecretStr(db_url)}))


@pytest.mark.asyncio
async def test_migration_0008_sourcevault_reviewer_doc_disposition_and_audit_pg17() -> None:
    """Verify reviewer SourceVault, doc disposition, denials, forged-actor, and audit."""
    from app.db import least_privilege_rls_transaction, open_tls_connection
    from tests.db_integration.test_postgres17_0007_phase5 import _InMemoryPrivateStorage

    settings = _pg_settings()
    admin_conn = open_tls_connection(settings, use_app_runtime=False)
    try:
        users = _seed_auth_users(admin_conn)
    finally:
        admin_conn.close()

    app_a = users["applicant_a"]
    rev_ok = users["reviewer_assigned"]
    rev_no = users["reviewer_unassigned"]
    admin = users["admin"]

    know_repo = PostgresKnowledgeRepository(settings)
    svc = DeterministicCaseService(repo=PostgresCaseRepository(settings), settings=settings)

    # 1. SourceVault reviewer draft->reviewed->active & denials under regready_app_runtime
    parsed = await parse_pdf_document(build_synthetic_regulatory_pdf_bytes())
    src = RegulatorySourceRecord(
        source_code=f"SYN-0008-{uuid.uuid4().hex[:6]}",
        title="PG17 Migration 0008 Bounded Auth Helper Fixture",
        issuing_authority="RegReady Test Board",
        version_label="1.0.0-m0008",
        checksum_sha256=compute_sha256_hex(f"m0008-{uuid.uuid4()}".encode()),
        permitted_use=PermittedUseClass.SYNTHETIC_DEV,
        review_status=SourceReviewStatus.DRAFT,
        journey_code="SYNTHETIC-MSME-REG-2026",
        environment_classification=SourceEnvironmentClass.SYNTHETIC_DEV,
        is_synthetic=True,
        created_by=rev_ok.user_id,
    )
    chunks = chunk_regulatory_document(pages=parsed.pages, source=src)
    with pytest.raises(psycopg.Error):
        know_repo.create_draft_source(
            src.model_copy(update={"created_by": app_a.user_id}),
            chunks=chunks,
            principal=app_a,
        )

    created = know_repo.create_draft_source(src, chunks=chunks, principal=rev_ok)
    reviewed = SourceVaultManager.review_source(source=created, principal=rev_ok, approve=True)

    # Applicant denied (RLS) & forged reviewed_by rejected by trigger
    with pytest.raises((psycopg.Error, NotFoundDomainError, DomainValidationError)):
        know_repo.transition_source_status(
            created.source_id,
            expected_previous_status=SourceReviewStatus.DRAFT,
            updated_source=reviewed,
            principal=app_a,
        )
    with pytest.raises(psycopg.Error, match="reviewed_by"):
        know_repo.transition_source_status(
            created.source_id,
            expected_previous_status=SourceReviewStatus.DRAFT,
            updated_source=reviewed.model_copy(update={"reviewed_by": admin.user_id}),
            principal=rev_ok,
        )

    saved_rev = know_repo.transition_source_status(
        created.source_id,
        expected_previous_status=SourceReviewStatus.DRAFT,
        updated_source=reviewed,
        principal=rev_ok,
    )
    assert saved_rev.reviewed_by == rev_ok.user_id

    activated = SourceVaultManager.activate_source(
        source=saved_rev,
        principal=admin,
        organizer_journey_confirmed=False,
    )
    saved_act = know_repo.transition_source_status(
        created.source_id,
        expected_previous_status=SourceReviewStatus.REVIEWED,
        updated_source=activated,
        principal=admin,
    )
    assert saved_act.activated_by == admin.user_id
    assert saved_act.activated_at is not None

    # Active source immutability & non-deletable audit logs
    adm_chk = open_tls_connection(settings, use_app_runtime=False)
    try:
        with pytest.raises(psycopg.Error):
            with adm_chk.transaction():
                with adm_chk.cursor() as cur:
                    cur.execute(
                        "UPDATE public.regulatory_sources SET title = 'tampered' WHERE id = %s",
                        (saved_act.source_id,),
                    )
    finally:
        adm_chk.close()

    # 2. Assigned-reviewer document disposition + unassigned denial + forged reviewer rejection
    case_repo = PostgresCaseRepository(settings)
    case_a = svc.instantiate_synthetic_scenario(
        scenario_id="SCN-05-AMBIGUOUS-CONDITION",
        principal=app_a,
        apply_follow_up=True,
    )
    pdf_bytes = build_synthetic_pdf_document_bytes(
        [
            "M0008 Certificate",
            "Enterprise: M0008 Doc Disposition MSME",
            "Turnover: INR 3800000.00",
            "Workers: 7",
        ]
    )
    case_a, doc_a = svc.upload_case_document(
        case_id=case_a.case_id,
        principal=app_a,
        expected_revision=case_a.case_revision,
        document_type="synthetic_business_registration",
        filename="m0008_doc.pdf",
        mime_type="application/pdf",
        content=pdf_bytes,
        storage=_InMemoryPrivateStorage(),
    )
    manifest = build_synthetic_rule_manifest()
    ext = await extract_document_intelligence(
        case_id=case_a.case_id,
        document_id=doc_a.document_id,
        document_type=doc_a.document_type,
        mime_type=doc_a.mime_type,
        content=pdf_bytes,
        manifest=manifest,
        existing_facts=case_a.facts,
    )
    doc_a.page_count = ext.quality.page_count
    doc_a.is_scanned = ext.quality.is_scanned
    case_a.documents.append(doc_a)
    case_a.document_extractions.append(ext)
    case_a.case_revision += 1
    case_a = case_repo.save_case_with_revision_check(
        case_a, expected_revision=case_a.case_revision - 1, principal=app_a
    )
    svc.assign_escalation_reviewer(
        case_id=case_a.case_id,
        principal=admin,
        assigned_reviewer_id=rev_ok.user_id,
    )

    rt = open_tls_connection(settings, use_app_runtime=True)
    try:
        # Unassigned reviewer updates 0 rows (RLS denied)
        with least_privilege_rls_transaction(
            rt, user_id=rev_no.user_id, app_role=rev_no.role.value
        ) as cur:
            cur.execute(
                "UPDATE public.document_extractions SET reviewed_status = 'accepted', "
                "reviewed_by = %s WHERE id = %s",
                (rev_no.user_id, ext.extraction_id),
            )
            assert cur.rowcount == 0

        # Assigned reviewer forging another actor UUID fails provenance trigger
        with pytest.raises(psycopg.Error, match="authenticated reviewer identity"):
            with least_privilege_rls_transaction(
                rt, user_id=rev_ok.user_id, app_role=rev_ok.role.value
            ) as cur:
                cur.execute(
                    "UPDATE public.document_extractions SET reviewed_status = 'accepted', "
                    "reviewed_by = %s WHERE id = %s",
                    (admin.user_id, ext.extraction_id),
                )

        # Assigned reviewer valid disposition succeeds without auth schema USAGE
        with least_privilege_rls_transaction(
            rt, user_id=rev_ok.user_id, app_role=rev_ok.role.value
        ) as cur:
            cur.execute(
                "UPDATE public.document_extractions SET reviewed_status = 'accepted', "
                "reviewed_by = %s, confidence_notes = '0008 verified' WHERE id = %s",
                (rev_ok.user_id, ext.extraction_id),
            )
            assert cur.rowcount == 1

        # Original extracted_text remains immutable even for assigned reviewer
        with pytest.raises(psycopg.Error, match="Original extracted document evidence"):
            with least_privilege_rls_transaction(
                rt, user_id=rev_ok.user_id, app_role=rev_ok.role.value
            ) as cur:
                cur.execute(
                    "UPDATE public.document_extractions SET extracted_text = 'tamper' "
                    "WHERE id = %s",
                    (ext.extraction_id,),
                )

        # Audit logs remain append-only / non-deletable
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            with least_privilege_rls_transaction(
                rt, user_id=admin.user_id, app_role=admin.role.value
            ) as cur:
                cur.execute("DELETE FROM public.audit_logs WHERE case_id = %s", (case_a.case_id,))
    finally:
        rt.close()

    with pytest.raises(NotFoundDomainError):
        svc.get_case(case_id=case_a.case_id, principal=rev_no)
