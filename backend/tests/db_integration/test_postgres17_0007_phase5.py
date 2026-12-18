"""Live PostgreSQL 17 integration tests for Phase 5 Migration 0007, LangGraph checkpoints & PDFs."""

from __future__ import annotations

import json
import os
import uuid
from datetime import UTC, datetime

import httpx
import psycopg
import pytest
from pydantic import SecretStr

from app.adapters.llm_adapter import ConfigurableLLMAdapter
from app.adapters.speech_adapter import SarvamSpeechAdapter
from app.adapters.storage import PrivateDocumentStorage, SignedDownloadUrl, StoredObjectData
from app.db import close_connection_pools, least_privilege_rls_transaction, open_tls_connection
from app.modules.business_context import FactUpdateInput
from app.modules.vaani_engine.confirmation import CandidateConfirmationItem
from app.orchestration.langgraph_workflow import RegReadyWorkflowGraph
from app.repositories.postgres_repo import PostgresCaseRepository
from app.services import DeterministicCaseService
from tests.db_integration.test_postgres17_0006_runtime import _pg_settings, _seed_auth_users

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_PG17_FRESH_URL"),
    reason="Disposable PostgreSQL 17 integration URLs (TEST_PG17_FRESH_URL) not configured.",
)


class _InMemoryPrivateStorage(PrivateDocumentStorage):
    """Test-only private storage stub verifying 0007 artifact persistence in PostgreSQL."""

    def __init__(self) -> None:
        self._objects: dict[tuple[str, str], StoredObjectData] = {}

    def upload_object(
        self,
        *,
        bucket: str,
        object_path: str,
        content: bytes,
        content_type: str,
    ) -> None:
        key = (bucket, object_path)
        if key in self._objects:
            raise RuntimeError("Object already exists")
        self._objects[key] = StoredObjectData(
            content=content,
            content_type=content_type,
        )

    def download_object(self, *, bucket: str, object_path: str) -> StoredObjectData:
        return self._objects[(bucket, object_path)]

    def create_signed_download_url(
        self,
        *,
        bucket: str,
        object_path: str,
        expires_in_seconds: int = 30,
    ) -> SignedDownloadUrl:
        from datetime import UTC, datetime, timedelta

        return SignedDownloadUrl(
            signed_url=f"https://storage.local/{bucket}/{object_path}?exp={expires_in_seconds}",
            expires_in_seconds=expires_in_seconds,
            expires_at=datetime.now(UTC) + timedelta(seconds=expires_in_seconds),
        )

    def delete_object(self, *, bucket: str, object_path: str) -> None:
        self._objects.pop((bucket, object_path), None)


def _mock_llm(settings) -> ConfigurableLLMAdapter:
    llm_settings = settings.model_copy(
        update={
            "llm_provider": "gemini",
            "llm_model": "gemini-3.5-flash-lite",
            "llm_api_key": SecretStr("AIza_pg17_mock_key"),
            "llm_max_retries": 0,
        }
    )
    body = {
        "intent": "provide_facts",
        "detected_language_hint": "en-IN",
        "target_language_switch": None,
        "candidates": [
            {
                "field_id": "enterprise_sector",
                "raw_extracted_value": "manufacturing",
                "normalized_value_hint": "manufacturing",
                "value_type": "enum",
                "currency": None,
                "units": None,
                "transcript_evidence_span": "manufacturing",
                "is_correction": False,
                "correction_target": None,
                "is_negation": False,
                "is_approximate_or_ambiguous": False,
                "clarification_reason": None,
            }
        ],
        "missing_information_hints": [],
        "user_confirmation_target_ids": [],
    }
    resp_json = {
        "responseId": "pg17-mock-llm",
        "modelVersion": "gemini-3.5-flash-lite",
        "candidates": [{"content": {"parts": [{"text": json.dumps(body)}]}}],
        "usageMetadata": {
            "promptTokenCount": 100,
            "candidatesTokenCount": 40,
            "totalTokenCount": 140,
        },
    }
    return ConfigurableLLMAdapter(
        llm_settings,
        transport=httpx.MockTransport(
            lambda req: (
                httpx.Response(200, json={"embeddings": [{"values": [0.025] * 1536}]})
                if "batchEmbedContents" in req.url.path
                else httpx.Response(200, json=resp_json)
            )
        ),
        retry_base_delay=0.0,
    )


@pytest.mark.asyncio
async def test_phase5_migration_0007_checkpoints_rls_and_pdf_immutability_pg17() -> None:
    settings = _pg_settings()
    admin_conn = open_tls_connection(settings, use_app_runtime=False)
    try:
        users = _seed_auth_users(admin_conn)
        with admin_conn.cursor() as cur:
            cur.execute(
                "SELECT to_regclass('public.workflow_checkpoints') AS tbl, "
                "EXISTS (SELECT 1 FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'readiness_packs' "
                "AND column_name = 'artifact_sha256') AS has_art"
            )
            row = dict(cur.fetchone() or {})
            assert row["tbl"] is not None
            assert row["has_art"] is True
            # Isolate this test from earlier PG17 supersession tests that flagged ruleset review
            cur.execute(
                "UPDATE public.rulesets "
                "SET source_change_review_required = FALSE, impacted_by_source_id = NULL "
                "WHERE journey_code = 'SYNTHETIC-MSME-REG-2026'"
            )
        admin_conn.commit()
    finally:
        admin_conn.close()

    app_a = users["applicant_a"]
    app_b = users["applicant_b"]
    repo = PostgresCaseRepository(settings)
    svc = DeterministicCaseService(repo=repo, settings=settings)

    case = svc.create_case(
        principal=app_a,
        business_name="PG17 Phase5 MSME",
        preferred_language="en-IN",
    )
    wf = RegReadyWorkflowGraph(
        repo=repo,
        settings=settings,
        speech_adapter=SarvamSpeechAdapter(settings),
        llm_adapter=_mock_llm(settings),
    )

    # 1. Run text turn that extracts candidate fact and interrupts via LangGraph checkpoint
    step1 = await wf.run_turn(
        case_id=case.case_id,
        principal=app_a,
        expected_revision=case.case_revision,
        channel="text",
        language_code="en-IN",
        text_input="Our enterprise sector is manufacturing.",
    )
    assert step1.interrupted is True
    assert step1.checkpoint is not None
    assert step1.checkpoint.workflow_status == "awaiting_confirmation"

    # 2. Simulate genuine process restart: close DB pools, reinstantiate workflow, inspect & RESUME
    close_connection_pools()
    wf_restarted = RegReadyWorkflowGraph(
        repo=PostgresCaseRepository(settings),
        settings=settings,
        speech_adapter=SarvamSpeechAdapter(settings),
        llm_adapter=_mock_llm(settings),
    )
    state_after = wf_restarted.get_workflow_state(case_id=case.case_id, principal=app_a)
    assert state_after.has_checkpoint is True
    assert state_after.checkpoint is not None
    assert state_after.checkpoint.stale is False
    assert len(state_after.pending_candidates) >= 1

    # Execute actual Command(resume=...) on restarted instance from PG workflow_checkpoints
    cand_id = state_after.pending_candidates[0].candidate_id
    resumed = await wf_restarted.resume_workflow(
        case_id=case.case_id,
        principal=app_a,
        expected_revision=state_after.case_revision,
        items=[CandidateConfirmationItem(candidate_id=cand_id, action="confirm")],
    )
    assert resumed.interrupted is False
    assert "enterprise_sector" in resumed.confirmed_fact_keys
    assert "enterprise_sector" in resumed.case.facts

    # 3. Verify Applicant B is blocked & DB constraints enforce thread/owner/immutability
    rt_conn = open_tls_connection(settings, use_app_runtime=True)
    try:
        with least_privilege_rls_transaction(
            rt_conn, user_id=app_b.user_id, app_role=app_b.role.value
        ) as cur:
            cur.execute(
                "SELECT count(*) AS cnt FROM public.workflow_checkpoints WHERE case_id = %s",
                (case.case_id,),
            )
            assert int((cur.fetchone() or {})["cnt"]) == 0
    finally:
        rt_conn.close()

    admin_cp = open_tls_connection(settings, use_app_runtime=False)
    try:
        # Reject thread_id != case_id::text
        with pytest.raises(psycopg.Error):
            with admin_cp.transaction():
                with admin_cp.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO public.workflow_checkpoints (
                            thread_id, checkpoint_ns, checkpoint_id, case_id, owner_user_id,
                            workflow_status, case_revision, ruleset_version, checkpoint_json
                        )
                        VALUES (%s, '', %s, %s, %s, 'running', 0, '1.0.0', '{}'::jsonb)
                        """,
                        ("wrong-thread", str(uuid.uuid4()), case.case_id, app_a.user_id),
                    )
        # Reject owner_user_id mismatch with business_cases
        with pytest.raises(psycopg.Error):
            with admin_cp.transaction():
                with admin_cp.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO public.workflow_checkpoints (
                            thread_id, checkpoint_ns, checkpoint_id, case_id, owner_user_id,
                            workflow_status, case_revision, ruleset_version, checkpoint_json
                        )
                        VALUES (%s, '', %s, %s, %s, 'running', 0, '1.0.0', '{}'::jsonb)
                        """,
                        (case.case_id, str(uuid.uuid4()), case.case_id, app_b.user_id),
                    )
        # Reject reassigning checkpoint owner/case on UPDATE
        with pytest.raises(psycopg.Error):
            with admin_cp.transaction():
                with admin_cp.cursor() as cur:
                    cur.execute(
                        "UPDATE public.workflow_checkpoints SET owner_user_id = %s "
                        "WHERE case_id = %s",
                        (app_b.user_id, case.case_id),
                    )
    finally:
        admin_cp.close()

    # 4. Complete facts, generate readiness PDF & verify persistence + immutability
    cur_case = svc.get_case(case_id=case.case_id, principal=app_a)
    facts_to_set = [
        ("enterprise_sector", "manufacturing"),
        ("annual_turnover_inr", "4200000"),
        ("employee_count", 18),
        ("premises_ownership_type", "owned"),
        ("in_prohibited_heritage_zone", False),
        ("uses_hazardous_solvents", False),
        ("uses_automated_machinery", False),
    ]
    for fk, fval in facts_to_set:
        cur_case = svc.update_fact(
            case_id=cur_case.case_id,
            principal=app_a,
            expected_revision=cur_case.case_revision,
            update=FactUpdateInput(
                fact_key=fk,
                value=fval,
                source_evidence_ref=f"turn:{uuid.uuid4()}",
                source_type="user_text",
            ),
        )

    assert len(cur_case.packs) >= 2
    assert cur_case.packs[0].status == "invalidated"
    latest_pack = cur_case.packs[-1]
    assert latest_pack.status == "current"
    storage = _InMemoryPrivateStorage()
    agg_pdf, pack_pdf, meta = svc.generate_readiness_pdf(
        case_id=cur_case.case_id,
        pack_id=latest_pack.pack_id,
        principal=app_a,
        storage=storage,
    )
    assert meta.sha256_hash
    assert pack_pdf.artifact is not None
    assert len(pack_pdf.artifact.sha256_hash) == 64
    assert len(agg_pdf.packs) >= 2

    # Verify PDF artifact metadata survives fresh repository hydration
    svc_restarted = DeterministicCaseService(
        repo=PostgresCaseRepository(settings), settings=settings
    )
    rehydrated = svc_restarted.get_case(case_id=cur_case.case_id, principal=app_a)
    rehydrated_pack = next(p for p in rehydrated.packs if p.pack_id == pack_pdf.pack_id)
    assert rehydrated_pack.artifact is not None
    assert rehydrated_pack.artifact.sha256_hash == meta.sha256_hash

    # Verify DB trigger blocks mutating SHA-256, path, or partial NULL metadata loopholes
    admin_check = open_tls_connection(settings, use_app_runtime=False)
    try:
        with pytest.raises(psycopg.Error) as exc_info:
            with admin_check.transaction():
                with admin_check.cursor() as cur:
                    cur.execute(
                        "UPDATE public.readiness_packs SET artifact_sha256 = %s WHERE id = %s",
                        ("0" * 64, pack_pdf.pack_id),
                    )
        assert "cannot be overwritten" in str(exc_info.value)

        with pytest.raises(psycopg.Error):
            with admin_check.transaction():
                with admin_check.cursor() as cur:
                    cur.execute(
                        "UPDATE public.readiness_packs SET artifact_storage_path = %s "
                        "WHERE id = %s",
                        (
                            f"{app_a.user_id}/{cur_case.case_id}/{pack_pdf.pack_id}/tampered.pdf",
                            pack_pdf.pack_id,
                        ),
                    )

        with pytest.raises(psycopg.Error):
            with admin_check.transaction():
                with admin_check.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO public.readiness_packs (
                            id, case_id, pack_type, version_no, status, watermark_text,
                            payload_json, case_revision, readiness_outcome, artifact_filename
                        )
                        VALUES (
                            %s, %s, 'readiness_report', 99, 'current', 'SYNTHETIC PROTOTYPE - TEST',
                            '{}'::jsonb, 0, 'needs_clarification', 'partial-null-loophole.pdf'
                        )
                        """,
                        (str(uuid.uuid4()), cur_case.case_id),
                    )
    finally:
        admin_check.close()

    # Check an external mutation makes any previously paused checkpoint stale & unresumable
    step_pause = await wf_restarted.run_turn(
        case_id=case.case_id,
        principal=app_a,
        expected_revision=rehydrated.case_revision,
        channel="text",
        language_code="en-IN",
        text_input="Sector is manufacturing.",
    )
    assert step_pause.interrupted is True
    _ = svc_restarted.update_fact(
        case_id=cur_case.case_id,
        principal=app_a,
        expected_revision=step_pause.case.case_revision,
        update=FactUpdateInput(
            fact_key="employee_count",
            value=20,
            source_evidence_ref=f"turn:{uuid.uuid4()}",
            source_type="user_text",
        ),
    )
    stale_state = wf_restarted.get_workflow_state(case_id=case.case_id, principal=app_a)
    assert stale_state.checkpoint is not None
    assert stale_state.checkpoint.stale is True


_ARTIFACT_REQUIRED_FIELDS = (
    "artifact_storage_bucket",
    "artifact_storage_path",
    "artifact_filename",
    "artifact_mime_type",
    "artifact_sha256",
    "artifact_size_bytes",
    "artifact_generated_at",
    "artifact_case_revision",
    "artifact_language",
)


@pytest.mark.parametrize(
    "scenario",
    [
        "empty_accepted",
        "full_valid_accepted",
        *[f"reject_null:{field}" for field in _ARTIFACT_REQUIRED_FIELDS],
    ],
)
def test_readiness_pack_artifact_completeness_null_matrix_pg17(scenario: str) -> None:
    """Verify chk_readiness_packs_artifact_completeness rejects any single-field NULL."""
    settings = _pg_settings()
    admin_conn = open_tls_connection(settings, use_app_runtime=False)
    try:
        users = _seed_auth_users(admin_conn)
    finally:
        admin_conn.close()

    app_a = users["applicant_a"]
    svc = DeterministicCaseService(repo=PostgresCaseRepository(settings), settings=settings)
    case = svc.create_case(
        principal=app_a,
        business_name="PG17 Artifact Completeness Matrix MSME",
        preferred_language="en-IN",
    )
    pack_id = str(uuid.uuid4())
    valid_artifact = {
        "artifact_storage_bucket": "readiness-artifacts",
        "artifact_storage_path": f"{app_a.user_id}/{case.case_id}/{pack_id}/report.pdf",
        "artifact_filename": "report.pdf",
        "artifact_mime_type": "application/pdf",
        "artifact_sha256": "a" * 64,
        "artifact_size_bytes": 1024,
        "artifact_generated_at": datetime.now(UTC),
        "artifact_case_revision": 0,
        "artifact_language": "en-IN",
    }

    if scenario == "empty_accepted":
        artifact_vals = dict.fromkeys(_ARTIFACT_REQUIRED_FIELDS, None)
        expect_reject = False
    elif scenario == "full_valid_accepted":
        artifact_vals = dict(valid_artifact)
        expect_reject = False
    else:
        missing_field = scenario.split(":", 1)[1]
        artifact_vals = dict(valid_artifact)
        artifact_vals[missing_field] = None
        expect_reject = True

    insert_sql = """
        INSERT INTO public.readiness_packs (
            id, case_id, pack_type, version_no, status, watermark_text,
            payload_json, case_revision, readiness_outcome,
            artifact_storage_bucket, artifact_storage_path, artifact_filename,
            artifact_mime_type, artifact_sha256, artifact_size_bytes,
            artifact_generated_at, artifact_case_revision, artifact_language
        )
        VALUES (
            %s, %s, 'readiness_report', 101, 'current', 'SYNTHETIC PROTOTYPE - TEST',
            '{}'::jsonb, 0, 'needs_clarification',
            %s, %s, %s, %s, %s, %s, %s, %s, %s
        )
        RETURNING id
    """
    params = (
        pack_id,
        case.case_id,
        artifact_vals["artifact_storage_bucket"],
        artifact_vals["artifact_storage_path"],
        artifact_vals["artifact_filename"],
        artifact_vals["artifact_mime_type"],
        artifact_vals["artifact_sha256"],
        artifact_vals["artifact_size_bytes"],
        artifact_vals["artifact_generated_at"],
        artifact_vals["artifact_case_revision"],
        artifact_vals["artifact_language"],
    )

    conn = open_tls_connection(settings, use_app_runtime=False)
    try:
        if expect_reject:
            with pytest.raises(psycopg.errors.CheckViolation) as exc_info:
                with conn.transaction():
                    with conn.cursor() as cur:
                        cur.execute(insert_sql, params)
            assert "chk_readiness_packs_artifact_completeness" in str(exc_info.value)
        else:
            with conn.cursor() as cur:
                cur.execute(insert_sql, params)
                row = cur.fetchone()
                assert row is not None
                assert str(row["id"]) == pack_id
            conn.commit()
    finally:
        conn.close()
