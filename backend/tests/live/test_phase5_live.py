"""Live Phase 5 end-to-end verification against remote Supabase (Migration 0007) & providers.

Verifies post-Migration-0007 controls WITHOUT modifying ruleset staleness flags:
1. Live catalog, checkpoint RLS, ownership constraints, and PDF artifact immutability.
2. Actual live LangGraph interrupt and Command(resume=...) across a real FastAPI restart.
3. Live pgvector + FTS hybrid retrieval and CitationGuard, including missing-source abstention.
4. Generating & downloading a real watermarked PDF from private Supabase Storage.
5. Historical PDF safety (?historical=true vs 422), cross-user block, and URL expiry.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import time
import uuid

import httpx
import psycopg
import pymupdf
import pytest

from app.adapters.llm_adapter import ConfigurableLLMAdapter
from app.adapters.speech_adapter import SarvamSpeechAdapter
from app.adapters.storage import SupabasePrivateStorageAdapter
from app.core.config import Settings, get_settings
from app.core.security import AuthPrincipal, UserRole
from app.db import least_privilege_rls_transaction, open_tls_connection
from app.modules.doc_intel import build_synthetic_pdf_document_bytes, extract_document_intelligence
from app.modules.knowledge_engine import (
    CitationGuard,
    ConfigurableEmbeddingAdapter,
    PermittedUseClass,
    RetrievalQueryFilter,
    SourceEnvironmentClass,
    SourceReviewStatus,
    build_synthetic_regulatory_pdf_bytes,
)
from app.modules.knowledge_engine.citation_guard import CitationClaim, StatementClassification
from app.modules.synthetic_journey import build_synthetic_rule_manifest
from app.repositories.knowledge_repo import PostgresKnowledgeRepository
from app.repositories.postgres_repo import PostgresCaseRepository
from app.services import DeterministicCaseService
from app.services.knowledge_doc_service import KnowledgeDocService
from tests.live.test_stage_a_supabase_persistence import (
    BACKEND_DIR,
    LiveTestUser,
    _find_free_port,
    _provision_and_login_user,
)

pytestmark = pytest.mark.asyncio

EXPECTED_0007_SHA256 = "18838fe6da8c4dbcdde7dc2323e002cb96ddd14d0df3605e8298df65cd60c120"
EXPECTED_0008_SHA256 = "e94f29874b5c3bab96b3c190cf64272568e62183d7883db401156f76700edd61"


def _login_live_identities(settings: Settings) -> dict[str, LiveTestUser]:
    admin_conn = open_tls_connection(settings, use_app_runtime=False)
    try:
        return {
            "applicant_a": _provision_and_login_user(
                settings, admin_conn, label="phase5_app_a", role=UserRole.MSME_APPLICANT
            ),
            "applicant_b": _provision_and_login_user(
                settings, admin_conn, label="phase5_app_b", role=UserRole.MSME_APPLICANT
            ),
            "reviewer": _provision_and_login_user(
                settings, admin_conn, label="phase5_reviewer", role=UserRole.REVIEWER
            ),
            "reviewer_unassigned": _provision_and_login_user(
                settings, admin_conn, label="phase5_rev_unassigned", role=UserRole.REVIEWER
            ),
            "admin": _provision_and_login_user(
                settings, admin_conn, label="phase5_admin", role=UserRole.ADMIN
            ),
        }
    finally:
        admin_conn.close()


def _to_principal(user: LiveTestUser) -> AuthPrincipal:
    return AuthPrincipal(
        user_id=user.user_id,
        role=user.role,
        email=user.email,
        auth_provider="supabase",
    )


async def test_phase5_live_langgraph_restart_abstention_and_pdf_storage() -> None:
    """Verify remote 0007 catalog, missing-source abstention, restart resume, and PDF security."""
    settings = get_settings()
    if not (
        settings.is_supabase_configured
        and settings.supabase_secret_key
        and settings.supabase_publishable_key
        and settings.is_llm_configured
        and settings.database_url
        and settings.app_database_url
    ):
        pytest.fail("Live Phase 5 test requires Supabase, PostgreSQL, and Gemini configuration.")

    # 1. Verify live catalog: Migration 0007 applied with matching checksum, RLS, checks & triggers
    admin_conn = open_tls_connection(settings, use_app_runtime=False)
    try:
        with admin_conn.cursor() as cur:
            cur.execute(
                "SELECT version, checksum_sha256 FROM public.schema_migrations ORDER BY version"
            )
            mig_map = {str(r["version"]): str(r["checksum_sha256"]) for r in cur.fetchall()}
            assert mig_map.get("0007") == EXPECTED_0007_SHA256

            cur.execute(
                "SELECT relname, relrowsecurity FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'public' "
                "AND relname IN ('workflow_checkpoints', 'readiness_packs')"
            )
            rls_rows = {str(r["relname"]): bool(r["relrowsecurity"]) for r in cur.fetchall()}
            assert rls_rows == {"workflow_checkpoints": True, "readiness_packs": True}

            cur.execute(
                "SELECT source_change_review_required FROM public.rulesets "
                "WHERE journey_code = 'SYNTHETIC-MSME-REG-2026' LIMIT 1"
            )
            rs_row = cur.fetchone()
            assert rs_row is not None
            # Preserve ruleset staleness protections: never clear this flag inside live tests
            assert bool(rs_row["source_change_review_required"]) is False
        admin_conn.rollback()
    finally:
        admin_conn.close()

    users = _login_live_identities(settings)
    app_a = users["applicant_a"]
    app_b = users["applicant_b"]
    app_a_p = _to_principal(app_a)

    # 2. Live PGvector missing-source / out-of-scope abstention check via regready_app_runtime
    know_repo = PostgresKnowledgeRepository(settings)
    embedder = ConfigurableEmbeddingAdapter(
        settings=settings,
        llm_adapter=ConfigurableLLMAdapter(settings),
    )
    q_miss = "cryptocurrency mining exchange tax exemption section 999"
    emb_res = await embedder.embed_texts([q_miss], task_type="RETRIEVAL_QUERY")
    q_vec = emb_res.vector_for_text(q_miss)
    assert q_vec is not None
    assert len(q_vec) == 1536

    miss_ret = know_repo.query_hybrid_sql(
        query=q_miss,
        query_embedding=q_vec,
        flt=RetrievalQueryFilter(
            journey_code="SYNTHETIC-MISSING-SOURCE-JOURNEY",
            environment_classification=SourceEnvironmentClass.SYNTHETIC_DEV,
        ),
        principal=app_a_p,
    )
    assert miss_ret.abstained is True
    assert len(miss_ret.results) == 0

    # 3. Actual Live LangGraph interrupt -> Real FastAPI Process Restart -> Command(resume=...)
    port = _find_free_port()
    base_api = f"http://127.0.0.1:{port}/api/v1"
    env_vars = os.environ.copy()
    env_vars["DEV_REPOSITORY_MODE"] = "disabled"

    def _start_server() -> subprocess.Popen[str]:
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
        deadline = time.time() + 25.0
        while time.time() < deadline:
            try:
                r = httpx.get(f"{base_api}/health", timeout=1.0)
                if r.status_code == 200:
                    return proc
            except Exception:
                time.sleep(0.25)
        proc.terminate()
        raise RuntimeError("Live Phase 5 uvicorn server failed to start.")

    headers_a = {"Authorization": f"Bearer {app_a.access_token}"}
    headers_b = {"Authorization": f"Bearer {app_b.access_token}"}
    storage = SupabasePrivateStorageAdapter(settings)
    uploaded_pdf_bucket: str | None = None
    uploaded_pdf_path: str | None = None

    proc1 = _start_server()
    proc2: subprocess.Popen[str] | None = None
    case_id = ""
    pack_cur_id = ""
    try:
        with httpx.Client(timeout=60.0) as client:
            c_res = client.post(
                f"{base_api}/cases",
                headers=headers_a,
                json={
                    "business_name": "Kaveri Live Phase 5 Foundry",
                    "preferred_language": "en-IN",
                },
            )
            assert c_res.status_code == 201, c_res.text
            case_obj = c_res.json()
            case_id = case_obj["case_id"]
            rev = case_obj["case_revision"]

            turn_res = client.post(
                f"{base_api}/cases/{case_id}/workflow/text-turn",
                headers=headers_a,
                json={
                    "expected_revision": rev,
                    "language_code": "en-IN",
                    "text": (
                        "Our enterprise operates in the manufacturing sector with "
                        "annual turnover of 42 lakh rupees and 8 employees. "
                        "Our premises are owned, not in any prohibited heritage zone, "
                        "and we do not use hazardous solvents."
                    ),
                    "idempotency_key": f"live-p5-turn-{uuid.uuid4()}",
                },
            )
            assert turn_res.status_code == 200, turn_res.text
            turn_body = turn_res.json()
            assert turn_body["interrupted"] is True
            assert len(turn_body["candidates"]) >= 1
            assert turn_body["checkpoint"] is not None
            assert turn_body["checkpoint"]["workflow_status"] == "awaiting_confirmation"

        # Terminate Uvicorn #1 and restart fresh Uvicorn #2
        proc1.terminate()
        proc1.wait(timeout=10)
        proc2 = _start_server()

        with httpx.Client(timeout=60.0) as client:
            st_res = client.get(f"{base_api}/cases/{case_id}/workflow/state", headers=headers_a)
            assert st_res.status_code == 200, st_res.text
            st_body = st_res.json()
            assert st_body["has_checkpoint"] is True
            assert st_body["checkpoint"]["stale"] is False
            pending = st_body["pending_candidates"]
            assert len(pending) >= 1

            # Cross-user Applicant B blocked from checkpoint inspection & resume
            b_st = client.get(f"{base_api}/cases/{case_id}/workflow/state", headers=headers_b)
            assert b_st.status_code in {403, 404}
            b_res = client.post(
                f"{base_api}/cases/{case_id}/workflow/resume",
                headers=headers_b,
                json={
                    "expected_revision": st_body["case_revision"],
                    "items": [{"candidate_id": pending[0]["candidate_id"], "action": "confirm"}],
                },
            )
            assert b_res.status_code in {403, 404}

            # Confirm extracted candidates via Command(resume=...) after restart
            resume_res = client.post(
                f"{base_api}/cases/{case_id}/workflow/resume",
                headers=headers_a,
                json={
                    "expected_revision": st_body["case_revision"],
                    "items": [
                        {"candidate_id": c["candidate_id"], "action": "confirm"} for c in pending
                    ],
                    "presented_candidate_ids": [c["candidate_id"] for c in pending],
                    "idempotency_key": f"live-p5-resume-{uuid.uuid4()}",
                },
            )
            assert resume_res.status_code == 200, resume_res.text
            res_body = resume_res.json()
            assert res_body["interrupted"] is False
            cur_case = res_body["case"]
            rev = cur_case["case_revision"]

            # Ensure all 6 pathway facts are confirmed if Gemini skipped any
            fallback_facts = {
                "enterprise_sector": "manufacturing",
                "annual_turnover_inr": "4200000.00",
                "employee_count": 8,
                "premises_ownership_type": "owned",
                "in_prohibited_heritage_zone": False,
                "uses_hazardous_solvents": False,
            }
            for fk, fval in fallback_facts.items():
                if fk not in cur_case["facts"]:
                    f_res = client.post(
                        f"{base_api}/cases/{case_id}/facts",
                        headers=headers_a,
                        json={
                            "expected_revision": rev,
                            "fact_key": fk,
                            "value": fval,
                            "source_type": "user_edit",
                            "source_evidence_ref": "turn:live-p5-completion",
                        },
                    )
                    assert f_res.status_code == 200, f_res.text
                    cur_case = f_res.json()
                    rev = cur_case["case_revision"]

            assert cur_case["evaluated_pathway"] == "PATHWAY_MICRO_EXEMPT_FILING"
            pack_cur = cur_case["packs"][-1]
            assert pack_cur["status"] == "current"
            pack_cur_id = pack_cur["pack_id"]

            # 4. Generate & download real watermarked PDF from private Supabase Storage
            pdf_gen = client.post(
                f"{base_api}/cases/{case_id}/readiness/{pack_cur_id}/pdf",
                headers=headers_a,
            )
            assert pdf_gen.status_code == 200, pdf_gen.text
            rev = pdf_gen.json()["case"]["case_revision"]
            pdf_meta = pdf_gen.json()["artifact"]
            uploaded_pdf_bucket = pdf_meta["storage_bucket"]
            uploaded_pdf_path = pdf_meta["storage_object_path"]
            assert uploaded_pdf_bucket == settings.supabase_storage_packs_bucket
            assert len(pdf_meta["sha256_hash"]) == 64

            dl_ok = client.get(
                f"{base_api}/cases/{case_id}/readiness/{pack_cur_id}/pdf/download",
                headers=headers_a,
            )
            assert dl_ok.status_code == 200, dl_ok.text
            assert dl_ok.headers["content-type"].startswith("application/pdf")
            assert dl_ok.headers.get("x-regready-pack-status") == "current"
            assert dl_ok.content.startswith(b"%PDF-")
            assert hashlib.sha256(dl_ok.content).hexdigest() == pdf_meta["sha256_hash"]

            doc_cur = pymupdf.open(stream=dl_ok.content, filetype="pdf")
            cur_text = "\n".join(page.get_text("text") for page in doc_cur)
            assert "SYNTHETIC PROTOTYPE" in cur_text

            # 5. Cross-user PDF access rejection & signed URL expiry (5s TTL)
            assert (
                client.post(
                    f"{base_api}/cases/{case_id}/readiness/{pack_cur_id}/pdf",
                    headers=headers_b,
                ).status_code
                in {403, 404}
            )
            assert (
                client.get(
                    f"{base_api}/cases/{case_id}/readiness/{pack_cur_id}/pdf/download",
                    headers=headers_b,
                ).status_code
                in {403, 404}
            )
            assert (
                client.post(
                    f"{base_api}/cases/{case_id}/readiness/{pack_cur_id}/pdf/download-url",
                    headers=headers_b,
                    json={"expires_in_seconds": 10},
                ).status_code
                in {403, 404}
            )

            surl_res = client.post(
                f"{base_api}/cases/{case_id}/readiness/{pack_cur_id}/pdf/download-url",
                headers=headers_a,
                json={"expires_in_seconds": 5},
            )
            assert surl_res.status_code == 200, surl_res.text
            signed_url = surl_res.json()["signed_url"]
            s_dl = client.get(signed_url)
            assert s_dl.status_code == 200
            assert hashlib.sha256(s_dl.content).hexdigest() == pdf_meta["sha256_hash"]

            time.sleep(6.2)
            s_exp = client.get(signed_url)
            assert s_exp.status_code in {400, 401, 403, 404}

            # 6. Historical PDF safety after fact change invalidates pack_cur_id
            mut_res = client.post(
                f"{base_api}/cases/{case_id}/facts",
                headers=headers_a,
                json={
                    "expected_revision": rev,
                    "fact_key": "employee_count",
                    "value": 9,
                    "source_type": "user_edit",
                    "source_evidence_ref": "turn:live-p5-invalidate",
                },
            )
            assert mut_res.status_code == 200, mut_res.text

            assert (
                client.post(
                    f"{base_api}/cases/{case_id}/readiness/{pack_cur_id}/pdf",
                    headers=headers_a,
                ).status_code
                == 422
            )
            assert (
                client.post(
                    f"{base_api}/cases/{case_id}/readiness/{pack_cur_id}/pdf/download-url",
                    headers=headers_a,
                    json={"expires_in_seconds": 10},
                ).status_code
                == 422
            )
            dl_refused = client.get(
                f"{base_api}/cases/{case_id}/readiness/{pack_cur_id}/pdf/download",
                headers=headers_a,
            )
            assert dl_refused.status_code == 422

            dl_hist = client.get(
                f"{base_api}/cases/{case_id}/readiness/{pack_cur_id}/pdf/download?historical=true",
                headers=headers_a,
            )
            assert dl_hist.status_code == 200, dl_hist.text
            assert dl_hist.headers.get("x-regready-pack-status") == "invalidated"
            doc_hist = pymupdf.open(stream=dl_hist.content, filetype="pdf")
            hist_text = "\n".join(page.get_text("text") for page in doc_hist)
            assert "HISTORICAL / INVALIDATED" in hist_text

        # 7. Verify live RLS & database trigger protections directly on regready-ai
        rt_conn = open_tls_connection(settings, use_app_runtime=True)
        try:
            with least_privilege_rls_transaction(
                rt_conn, user_id=app_b.user_id, app_role=app_b.role.value
            ) as cur:
                cur.execute(
                    "SELECT count(*) AS cnt FROM public.workflow_checkpoints WHERE case_id = %s",
                    (case_id,),
                )
                assert int((cur.fetchone() or {})["cnt"]) == 0
        finally:
            rt_conn.close()

        adm_verify = open_tls_connection(settings, use_app_runtime=False)
        try:
            with pytest.raises(psycopg.Error):
                with adm_verify.transaction():
                    with adm_verify.cursor() as cur:
                        cur.execute(
                            "UPDATE public.readiness_packs SET artifact_sha256 = %s WHERE id = %s",
                            ("0" * 64, pack_cur_id),
                        )
            with pytest.raises(psycopg.Error):
                with adm_verify.transaction():
                    with adm_verify.cursor() as cur:
                        cur.execute(
                            "UPDATE public.workflow_checkpoints SET owner_user_id = %s "
                            "WHERE case_id = %s",
                            (app_b.user_id, case_id),
                        )
            # Verify chk_readiness_packs_artifact_completeness rejects single-NULL bucket on live DB
            with pytest.raises(psycopg.errors.CheckViolation):
                with adm_verify.transaction():
                    with adm_verify.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO public.readiness_packs (
                                id, case_id, pack_type, version_no, status, watermark_text,
                                payload_json, case_revision, readiness_outcome,
                                artifact_storage_bucket, artifact_storage_path, artifact_filename,
                                artifact_mime_type, artifact_sha256, artifact_size_bytes,
                                artifact_generated_at, artifact_case_revision, artifact_language
                            )
                            VALUES (
                                %s, %s, 'readiness_report', 999, 'current',
                                'SYNTHETIC PROTOTYPE - TEST',
                                '{}'::jsonb, 0, 'needs_clarification',
                                NULL, %s, 'x.pdf', 'application/pdf', %s, 100,
                                timezone('utc', now()), 0, 'en-IN'
                            )
                            """,
                            (
                                str(uuid.uuid4()),
                                case_id,
                                f"{app_a.user_id}/{case_id}/fake/x.pdf",
                                "b" * 64,
                            ),
                        )
        finally:
            adm_verify.close()
    finally:
        for p in (proc1, proc2):
            if p is not None and p.poll() is None:
                p.terminate()
                try:
                    p.wait(timeout=10)
                except Exception:
                    p.kill()
        if uploaded_pdf_bucket and uploaded_pdf_path:
            try:
                storage.delete_object(bucket=uploaded_pdf_bucket, object_path=uploaded_pdf_path)
            except Exception as exc:
                print(f"Cleanup storage warning: {exc}")


async def test_phase5_live_sourcevault_and_hybrid_rag_citation_guard() -> None:
    """Verify SourceVault activation -> Gemini 1536-d pgvector Hybrid RAG -> CitationGuard live."""
    settings = get_settings()
    users = _login_live_identities(settings)
    app_a_p = _to_principal(users["applicant_a"])
    admin_p = _to_principal(users["admin"])

    know_repo = PostgresKnowledgeRepository(settings)
    case_repo = PostgresCaseRepository(settings)
    kdoc_svc = KnowledgeDocService(
        case_repo=case_repo,
        knowledge_repo=know_repo,
        settings=settings,
        llm_adapter=ConfigurableLLMAdapter(settings),
        speech_adapter=SarvamSpeechAdapter(settings),
    )

    existing_active = [
        s
        for s in know_repo.list_sources(
            environment=SourceEnvironmentClass.SYNTHETIC_DEV,
            principal=admin_p,
        )
        if s.review_status == SourceReviewStatus.ACTIVE
        and s.journey_code == "SYNTHETIC-MSME-REG-2026"
    ]
    if not existing_active:
        reg = await kdoc_svc.register_and_ingest_source(
            principal=admin_p,
            source_code="SYNTHETIC-MSME-REG-2026",
            title="Synthetic Prototype MSME Registration & Inspection Fixture PDF",
            issuing_authority="RegReady Synthetic Fixture Board (NOT GOVT)",
            version_label=f"1.0.0-live-{uuid.uuid4().hex[:6]}",
            document_type="synthetic_fixture",
            jurisdiction="India",
            language="en-IN",
            permitted_use=PermittedUseClass.SYNTHETIC_DEV,
            journey_code="SYNTHETIC-MSME-REG-2026",
            is_synthetic=True,
            file_bytes=build_synthetic_regulatory_pdf_bytes(),
            generate_embeddings=True,
        )
        assert reg.embedded_chunk_count > 0
        await kdoc_svc.review_source(
            source_id=reg.source.source_id,
            principal=admin_p,
            approve=True,
            review_notes="Approved synthetic dev fixture for live Phase 5 verification.",
        )
        await kdoc_svc.activate_source(
            source_id=reg.source.source_id,
            principal=admin_p,
        )

    embedder = ConfigurableEmbeddingAdapter(
        settings=settings,
        llm_adapter=ConfigurableLLMAdapter(settings),
    )
    q_hit = "manufacturing annual turnover 50 lakh micro exempt filing"
    emb_res = await embedder.embed_texts([q_hit], task_type="RETRIEVAL_QUERY")
    q_vec = emb_res.vector_for_text(q_hit)
    assert q_vec is not None
    hit_ret = know_repo.query_hybrid_sql(
        query=q_hit,
        query_embedding=q_vec,
        flt=RetrievalQueryFilter(
            journey_code="SYNTHETIC-MSME-REG-2026",
            environment_classification=SourceEnvironmentClass.SYNTHETIC_DEV,
        ),
        principal=app_a_p,
    )
    assert hit_ret.abstained is False
    assert len(hit_ret.results) >= 1

    top_item = hit_ret.results[0]
    guard_ok = CitationGuard.validate(
        proposed_explanation=f"Grounded synthetic clause {top_item.chunk.clause_ref}.",
        proposed_citations=[
            CitationClaim(
                claim_text=f"Synthetic check under {top_item.chunk.clause_ref}",
                classification=StatementClassification.EXACT_QUOTE,
                source_id=top_item.source.source_id,
                source_version=top_item.source.version_label,
                page_number=top_item.chunk.page_number,
                clause_ref=top_item.chunk.clause_ref,
                supporting_span=top_item.chunk.clause_text[:80],
            )
        ],
        retrieved=hit_ret.results,
        expected_env=SourceEnvironmentClass.SYNTHETIC_DEV,
    )
    assert guard_ok.suppressed is False
    assert len(guard_ok.valid_citations) == 1
    assert len(guard_ok.rejected_citations) == 0


async def test_phase5_live_reviewer_doc_disposition_and_auth_compat() -> None:
    """Verify Migration 0008 privilege boundary & live reviewer document_extractions writes."""
    settings = get_settings()
    users = _login_live_identities(settings)
    app_a_p = _to_principal(users["applicant_a"])
    rev_ok_p = _to_principal(users["reviewer"])
    rev_no_p = _to_principal(users["reviewer_unassigned"])
    admin_p = _to_principal(users["admin"])

    # 1. Verify Migration 0008 checksum & narrow privilege boundary on hosted regready-ai
    adm = open_tls_connection(settings, use_app_runtime=False)
    try:
        with adm.cursor() as cur:
            cur.execute(
                "SELECT checksum_sha256 FROM public.schema_migrations WHERE version = '0008'"
            )
            assert str((cur.fetchone() or {})["checksum_sha256"]) == EXPECTED_0008_SHA256
            cur.execute(
                """
                SELECT
                    has_schema_privilege('regready_app_runtime', 'auth', 'USAGE') AS rt_auth,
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
                    ) AS rt_exec
                """
            )
            priv = dict(cur.fetchone() or {})
            assert priv["rt_auth"] is False
            assert priv["pub_exec"] is False
            assert priv["anon_exec"] is False
            assert priv["auth_exec"] is False
            assert priv["rt_exec"] is True
        adm.rollback()
    finally:
        adm.close()

    case_repo = PostgresCaseRepository(settings)
    svc = DeterministicCaseService(repo=case_repo, settings=settings)
    storage = SupabasePrivateStorageAdapter(settings)
    uploaded_bucket: str | None = None
    uploaded_path: str | None = None
    try:
        case_a = svc.instantiate_synthetic_scenario(
            scenario_id="SCN-05-AMBIGUOUS-CONDITION",
            principal=app_a_p,
            apply_follow_up=True,
        )
        pdf_bytes = build_synthetic_pdf_document_bytes(
            [
                "Live 0008 DocIntel Disposition Test",
                "Annual Turnover: INR 3800000.00",
                "Workers: 7",
            ]
        )
        case_a, doc_a = svc.upload_case_document(
            case_id=case_a.case_id,
            principal=app_a_p,
            expected_revision=case_a.case_revision,
            document_type="synthetic_business_registration",
            filename="live_0008_doc.pdf",
            mime_type="application/pdf",
            content=pdf_bytes,
            storage=storage,
        )
        uploaded_bucket = doc_a.storage_bucket
        uploaded_path = doc_a.storage_object_path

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
            case_a, expected_revision=case_a.case_revision - 1, principal=app_a_p
        )
        svc.assign_escalation_reviewer(
            case_id=case_a.case_id,
            principal=admin_p,
            assigned_reviewer_id=rev_ok_p.user_id,
        )

        rt = open_tls_connection(settings, use_app_runtime=True)
        try:
            # Direct auth.uid() & auth.users remain denied to regready_app_runtime
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                with least_privilege_rls_transaction(
                    rt, user_id=rev_ok_p.user_id, app_role=rev_ok_p.role.value
                ) as cur:
                    cur.execute("SELECT auth.uid()")

            # Unassigned reviewer updates 0 rows (RLS denied)
            with least_privilege_rls_transaction(
                rt, user_id=rev_no_p.user_id, app_role=rev_no_p.role.value
            ) as cur:
                cur.execute(
                    "UPDATE public.document_extractions SET reviewed_status = 'accepted', "
                    "reviewed_by = %s WHERE id = %s",
                    (rev_no_p.user_id, ext.extraction_id),
                )
                assert cur.rowcount == 0

            # Forged reviewed_by rejected by preserve_document_extraction_provenance()
            with pytest.raises(psycopg.Error, match="authenticated reviewer identity"):
                with least_privilege_rls_transaction(
                    rt, user_id=rev_ok_p.user_id, app_role=rev_ok_p.role.value
                ) as cur:
                    cur.execute(
                        "UPDATE public.document_extractions SET reviewed_status = 'accepted', "
                        "reviewed_by = %s WHERE id = %s",
                        (admin_p.user_id, ext.extraction_id),
                    )

            # Legitimate assigned reviewer disposition succeeds via public.current_auth_uid()
            with least_privilege_rls_transaction(
                rt, user_id=rev_ok_p.user_id, app_role=rev_ok_p.role.value
            ) as cur:
                cur.execute(
                    "UPDATE public.document_extractions SET reviewed_status = 'accepted', "
                    "reviewed_by = %s, confidence_notes = 'Hosted 0008 verified' WHERE id = %s",
                    (rev_ok_p.user_id, ext.extraction_id),
                )
                assert cur.rowcount == 1

            # Original extraction content stays immutable
            with pytest.raises(psycopg.Error, match="Original extracted document evidence"):
                with least_privilege_rls_transaction(
                    rt, user_id=rev_ok_p.user_id, app_role=rev_ok_p.role.value
                ) as cur:
                    cur.execute(
                        "UPDATE public.document_extractions SET extracted_text = 'tamper' "
                        "WHERE id = %s",
                        (ext.extraction_id,),
                    )
        finally:
            rt.close()
    finally:
        if uploaded_bucket and uploaded_path:
            try:
                storage.delete_object(bucket=uploaded_bucket, object_path=uploaded_path)
            except Exception as exc:
                print(f"Cleanup storage warning: {exc}")
