"""PostgreSQL 17 CI verification of Migration 0009 AuthorityBridge RLS, triggers & lifecycle."""

from __future__ import annotations

import os

import psycopg
import pytest

from app.core.exceptions import DomainValidationError, NotFoundDomainError
from app.core.security import UserRole
from app.db import close_connection_pools, least_privilege_rls_transaction, open_tls_connection
from app.modules.authority_bridge import EscalationResolutionOutcome, EscalationTriggerReason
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
from tests.db_integration.test_postgres17_0007_phase5 import _InMemoryPrivateStorage
from tests.db_integration.test_postgres17_0008_auth_compat import open_tls_connection_for_url

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_PG17_FRESH_URL"),
    reason="Disposable PostgreSQL 17 integration URLs (TEST_PG17_FRESH_URL) not configured.",
)


@pytest.mark.asyncio
async def test_migration_0009_authority_bridge_lifecycle_and_rls_pg17() -> None:
    """Verify 0009 triggers, append-only escalation_decisions, RLS revocation & restart survival."""
    settings = _pg_settings()
    expected_migs = {m.version: m.sha256 for m in discover_migrations()}
    assert "0009" in expected_migs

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
                        has_table_privilege(
                            'regready_app_runtime', 'public.escalation_decisions', 'SELECT'
                        ) AS rt_select,
                        has_table_privilege(
                            'regready_app_runtime', 'public.escalation_decisions', 'INSERT'
                        ) AS rt_insert,
                        has_table_privilege(
                            'regready_app_runtime', 'public.escalation_decisions', 'UPDATE'
                        ) AS rt_update,
                        has_table_privilege(
                            'regready_app_runtime', 'public.escalation_decisions', 'DELETE'
                        ) AS rt_delete
                    """
                )
                priv = cur.fetchone()
                assert priv is not None
                assert priv["rt_select"] is True
                assert priv["rt_insert"] is True
                assert priv["rt_update"] is False
                assert priv["rt_delete"] is False
        finally:
            adm.close()

    admin_conn = open_tls_connection(settings, use_app_runtime=False)
    try:
        principals = _seed_auth_users(admin_conn)
    finally:
        admin_conn.close()
    app_a = principals["applicant_a"]
    app_b = principals["applicant_b"]
    rev_ok = principals["reviewer_assigned"]
    rev_no = principals["reviewer_unassigned"]
    admin = principals["admin"]

    case_repo = PostgresCaseRepository(settings)
    know_repo = PostgresKnowledgeRepository(settings)
    svc = DeterministicCaseService(case_repo, settings)

    # Seed active synthetic SourceVault item cleanly so resolution citations resolve in PG
    pdf_src = build_synthetic_regulatory_pdf_bytes()
    src = RegulatorySourceRecord(
        source_code="SYN-P6-SRC-01",
        title="Synthetic Phase 6 Escalation Guidance",
        issuing_authority="Synthetic Authority",
        version_label="v1.0-syn",
        checksum_sha256=compute_sha256_hex(pdf_src),
        permitted_use=PermittedUseClass.SYNTHETIC_DEV,
        review_status=SourceReviewStatus.DRAFT,
        journey_code="SYNTHETIC-MSME-REG-2026",
        environment_classification=SourceEnvironmentClass.SYNTHETIC_DEV,
        is_synthetic=True,
        organizer_journey_confirmed=False,
        created_by=admin.user_id,
    )
    parsed = await parse_pdf_document(pdf_src)
    chunks = chunk_regulatory_document(pages=parsed.pages, source=src)
    created_src = know_repo.create_draft_source(src, chunks=chunks, principal=admin)
    reviewed_src = SourceVaultManager.review_source(
        source=created_src,
        principal=admin,
        approve=True,
    )
    know_repo.transition_source_status(
        created_src.source_id,
        expected_previous_status=SourceReviewStatus.DRAFT,
        updated_source=reviewed_src,
        principal=admin,
    )
    active_src = SourceVaultManager.activate_source(
        source=reviewed_src,
        principal=admin,
        organizer_journey_confirmed=False,
    )
    know_repo.transition_source_status(
        created_src.source_id,
        expected_previous_status=SourceReviewStatus.REVIEWED,
        updated_source=active_src,
        principal=admin,
    )

    # Instantiate ambiguous case for Applicant A + upload extraction
    case_a = svc.instantiate_synthetic_scenario(
        scenario_id="SCN-08-HUMAN-INTERVENTION",
        principal=app_a,
        apply_follow_up=True,
    )
    esc_id = case_a.escalations[0].escalation_id

    doc_pdf = build_synthetic_pdf_document_bytes(
        [
            "PG17 Phase 6 Evidence",
            "Enterprise: PG17 Phase 6 MSME",
            "Turnover: INR 4200000.00",
        ]
    )
    case_a, doc_a = svc.upload_case_document(
        case_id=case_a.case_id,
        principal=app_a,
        expected_revision=case_a.case_revision,
        document_type="synthetic_turnover_ledger",
        filename="p6_ev.pdf",
        mime_type="application/pdf",
        content=doc_pdf,
        storage=_InMemoryPrivateStorage(),
    )
    manifest = build_synthetic_rule_manifest()
    ext = await extract_document_intelligence(
        case_id=case_a.case_id,
        document_id=doc_a.document_id,
        document_type=doc_a.document_type,
        mime_type=doc_a.mime_type,
        content=doc_pdf,
        manifest=manifest,
        existing_facts=case_a.facts,
    )
    case_a.document_extractions.append(ext)
    case_a.case_revision += 1
    case_a = case_repo.save_case_with_revision_check(
        case_a, expected_revision=case_a.case_revision - 1, principal=app_a
    )

    # Duplicate active trigger rejected by DB partial unique index / service
    with pytest.raises(DomainValidationError):
        svc.request_escalation(
            case_id=case_a.case_id,
            principal=app_a,
            expected_revision=case_a.case_revision,
            trigger_reason=EscalationTriggerReason.AMBIGUOUS_REQUIREMENT,
            summary="Duplicate ambiguity escalation attempt",
        )

    # Cannot assign an MSME applicant as reviewer
    with pytest.raises(DomainValidationError):
        svc.assign_escalation_reviewer(
            case_id=case_a.case_id,
            principal=admin,
            assigned_reviewer_id=app_b.user_id,
            expected_revision=case_a.case_revision,
        )

    # Admin assigns Reviewer OK -> start review -> request clarification -> Applicant responds
    case_a = svc.assign_escalation_reviewer(
        case_id=case_a.case_id,
        principal=admin,
        assigned_reviewer_id=rev_ok.user_id,
        escalation_id=esc_id,
        expected_revision=case_a.case_revision,
    )
    assert len(svc.list_reviewer_queue(principal=rev_ok)) >= 1
    assert not any(
        item.case_id == case_a.case_id for item in svc.list_reviewer_queue(principal=rev_no)
    )

    case_a, _ = svc.request_escalation_clarification(
        case_id=case_a.case_id,
        escalation_id=esc_id,
        principal=rev_ok,
        expected_revision=case_a.case_revision,
        requested_questions=["Confirm annex unit usage in PG17."],
        reviewer_notes="Returning to applicant in PG17.",
    )
    case_a, _ = svc.respond_to_escalation(
        case_id=case_a.case_id,
        escalation_id=esc_id,
        principal=app_a,
        expected_revision=case_a.case_revision,
        clarification_response="Confirmed shared kitchen within main premises.",
    )
    case_a = svc.review_document_extraction_evidence(
        case_id=case_a.case_id,
        extraction_id=ext.extraction_id,
        principal=rev_ok,
        expected_revision=case_a.case_revision,
        disposition="accepted",
        notes="Turnover ledger verified consistently under AuthorityBridge.",
        escalation_id=esc_id,
    )
    case_a, resolved_esc = svc.resolve_escalation(
        case_id=case_a.case_id,
        escalation_id=esc_id,
        principal=rev_ok,
        expected_revision=case_a.case_revision,
        outcome=EscalationResolutionOutcome.CLARIFICATION_PROVIDED_RE_EVALUATE,
        reviewer_notes="Resolved via cited PG17 SourceVault entry.",
        cited_source_ids=[created_src.source_id],
        knowledge_repo=know_repo,
    )
    assert resolved_esc.status == "resolved"
    assert resolved_esc.resolved_by == rev_ok.user_id

    # Verify append-only escalation_decisions immutability & composite FK in PG17
    adm2 = open_tls_connection(settings, use_app_runtime=False)
    try:
        with pytest.raises(psycopg.Error):
            with adm2.transaction():
                with adm2.cursor() as cur:
                    cur.execute(
                        "UPDATE public.escalation_decisions SET summary = 'tamper' "
                        "WHERE escalation_id = %s",
                        (esc_id,),
                    )
        with pytest.raises(psycopg.Error):
            with adm2.transaction():
                with adm2.cursor() as cur:
                    cur.execute(
                        "DELETE FROM public.escalation_decisions WHERE escalation_id = %s",
                        (esc_id,),
                    )
    finally:
        adm2.close()

    # Admin reopens and reassigns to Reviewer No -> Reviewer OK access revoked immediately
    case_a, reopened_esc = svc.reopen_escalation(
        case_id=case_a.case_id,
        escalation_id=esc_id,
        principal=admin,
        expected_revision=case_a.case_revision,
        reason="PG17 reopen check",
    )
    assert reopened_esc.status == "in_review"
    assert reopened_esc.resolved_by is None
    assert reopened_esc.resolved_at is None
    case_a = svc.assign_escalation_reviewer(
        case_id=case_a.case_id,
        principal=admin,
        assigned_reviewer_id=rev_no.user_id,
        escalation_id=esc_id,
        expected_revision=case_a.case_revision,
    )
    with pytest.raises(NotFoundDomainError):
        case_repo.get_case(case_a.case_id, principal=rev_ok)

    # Second legitimate resolution by newly assigned Reviewer No preserves both historical records
    case_a, resolved_again = svc.resolve_escalation(
        case_id=case_a.case_id,
        escalation_id=esc_id,
        principal=rev_no,
        expected_revision=case_a.case_revision,
        outcome=EscalationResolutionOutcome.CLARIFICATION_PROVIDED_RE_EVALUATE,
        reviewer_notes="Second PG17 resolution by reassigned Reviewer No.",
        cited_source_ids=[created_src.source_id],
        knowledge_repo=know_repo,
    )
    assert resolved_again.status == "resolved"
    assert resolved_again.resolved_by == rev_no.user_id
    pg_res_decisions = [
        d for d in resolved_again.decision_history if d.action_type.value == "resolved"
    ]
    assert [d.actor_user_id for d in pg_res_decisions] == [rev_ok.user_id, rev_no.user_id]

    # Add a second escalation on the SAME case assigned to rev_ok for cross-escalation checks
    case_a, esc_2 = svc.request_escalation(
        case_id=case_a.case_id,
        principal=app_a,
        expected_revision=case_a.case_revision,
        trigger_reason=EscalationTriggerReason.USER_REQUESTED,
        summary="Second independent escalation on same case for cross-escalation RLS check.",
    )
    case_a = svc.assign_escalation_reviewer(
        case_id=case_a.case_id,
        principal=admin,
        assigned_reviewer_id=rev_ok.user_id,
        escalation_id=esc_2.escalation_id,
        expected_revision=case_a.case_revision,
    )
    # Put esc_2 in returned_to_user to verify applicant field-tampering protections via raw SQL
    case_a, _ = svc.request_escalation_clarification(
        case_id=case_a.case_id,
        escalation_id=esc_2.escalation_id,
        principal=rev_ok,
        expected_revision=case_a.case_revision,
        requested_questions=["Confirm annex address"],
        reviewer_notes="Returned esc_2 to applicant",
    )

    # Simulate backend restart: fresh repository hydrates full Phase 6 escalation & decisions
    restarted_repo = PostgresCaseRepository(settings)
    restarted_case = restarted_repo.get_case(case_a.case_id, principal=app_a)
    assert len(restarted_case.escalations[0].decision_history) >= 7
    assert restarted_case.escalations[0].dossier is not None
    assert restarted_case.document_extractions[0].reviewed_status == "accepted"

    # Direct PostgreSQL security checks under regready_app_runtime
    rt = open_tls_connection(settings, use_app_runtime=True)
    try:
        # 1. Forged actor_role rejected by escalation_decisions RLS / trigger
        with pytest.raises(psycopg.Error):
            with least_privilege_rls_transaction(
                rt, user_id=rev_ok.user_id, app_role=UserRole.REVIEWER.value
            ) as cur:
                cur.execute(
                    """
                    INSERT INTO public.escalation_decisions (
                        escalation_id, case_id, action_type, from_status, to_status,
                        actor_user_id, actor_role, summary, case_revision, ruleset_version
                    )
                    VALUES (%s, %s, 'review_started', 'in_review', 'in_review',
                            %s, 'admin', 'Forged admin role claim', 1, '1.0.0-synthetic')
                    """,
                    (esc_2.escalation_id, case_a.case_id, rev_ok.user_id),
                )

        # 2. Cross-escalation isolation: rev_ok (assigned to esc_2 on case_a) cannot insert
        #    decisions or update esc_1 (assigned to rev_no on same case_a)
        with pytest.raises(psycopg.Error):
            with least_privilege_rls_transaction(
                rt, user_id=rev_ok.user_id, app_role=UserRole.REVIEWER.value
            ) as cur:
                cur.execute(
                    """
                    INSERT INTO public.escalation_decisions (
                        escalation_id, case_id, action_type, from_status, to_status,
                        actor_user_id, actor_role, summary, case_revision, ruleset_version
                    )
                    VALUES (%s, %s, 'review_started', 'resolved', 'resolved',
                            %s, 'reviewer', 'Cross-esc hijack', 1, '1.0.0-synthetic')
                    """,
                    (esc_id, case_a.case_id, rev_ok.user_id),
                )

        # 3. Invalid initial reviewer assignment (applicant ID) rejected on INSERT
        with pytest.raises(psycopg.Error, match="reviewer or admin role"):
            with least_privilege_rls_transaction(
                rt, user_id=admin.user_id, app_role=UserRole.ADMIN.value
            ) as cur:
                cur.execute(
                    """
                    INSERT INTO public.escalation_cases (
                        case_id, trigger_reason, summary, status, assigned_reviewer_id,
                        last_action_by
                    )
                    VALUES (%s, 'missing_evidence', 'Bad assignee', 'open', %s, %s)
                    """,
                    (case_a.case_id, app_b.user_id, admin.user_id),
                )

        # 4. Forged last_action_by rejected on INSERT
        with pytest.raises(psycopg.Error, match="last_action_by"):
            with least_privilege_rls_transaction(
                rt, user_id=admin.user_id, app_role=UserRole.ADMIN.value
            ) as cur:
                cur.execute(
                    """
                    INSERT INTO public.escalation_cases (
                        case_id, trigger_reason, summary, status, last_action_by
                    )
                    VALUES (%s, 'missing_evidence', 'Forged last action', 'open', %s)
                    """,
                    (case_a.case_id, rev_ok.user_id),
                )

        # 5. Applicant cannot modify reviewer-controlled fields while returned_to_user
        with pytest.raises(psycopg.Error, match="cannot modify reviewer notes"):
            with least_privilege_rls_transaction(
                rt, user_id=app_a.user_id, app_role=UserRole.MSME_APPLICANT.value
            ) as cur:
                cur.execute(
                    """
                    UPDATE public.escalation_cases
                    SET status = 'in_review',
                        summary = 'Applicant tampered summary',
                        last_action_by = %s
                    WHERE id = %s
                    """,
                    (app_a.user_id, esc_2.escalation_id),
                )

        # 6. Applicant cannot update escalation_cases at all when status != returned_to_user
        with least_privilege_rls_transaction(
            rt, user_id=app_a.user_id, app_role=UserRole.MSME_APPLICANT.value
        ) as cur:
            cur.execute(
                "UPDATE public.escalation_cases SET status = 'open' WHERE id = %s",
                (esc_id,),
            )
            assert cur.rowcount == 0
    finally:
        rt.close()
        close_connection_pools()


@pytest.mark.parametrize(
    ("statement", "lock", "bounded_statement", "bounded_lock"),
    [(0, 0, 15000, 5000), (3000, 1000, 3000, 1000)],
)
def test_runtime_timeout_limits_are_local_and_preserve_stricter_settings(
    statement, lock, bounded_statement, bounded_lock
) -> None:
    with open_tls_connection(_pg_settings(), use_app_runtime=True) as conn:
        conn.autocommit = True
        conn.execute(
            "SELECT set_config('statement_timeout', %s, false), "
            "set_config('lock_timeout', %s, false)",
            (str(statement), str(lock)),
        )
        query = (
            "SELECT name, setting::int AS ms FROM pg_settings "
            "WHERE name IN ('statement_timeout', 'lock_timeout')"
        )
        with least_privilege_rls_transaction(
            conn, user_id="00000000-0000-4000-8000-000000000605", app_role="admin"
        ) as cur:
            cur.execute(query)
            assert {r["name"]: r["ms"] for r in cur.fetchall()} == {
                "statement_timeout": bounded_statement,
                "lock_timeout": bounded_lock,
            }
        assert {r["name"]: r["ms"] for r in conn.execute(query).fetchall()} == {
            "statement_timeout": statement,
            "lock_timeout": lock,
        }
