"""Live Phase 7 verification: Gemini 1536-d RAG, Gemini Vision OCR & PostgreSQL persistence."""

from __future__ import annotations

import pytest

from app.core.config import get_settings
from app.core.exceptions import UnauthorizedActionError
from app.core.security import AuthPrincipal, UserRole
from app.db import open_tls_connection
from app.modules.evaluation_harness.runner import (
    run_unified_phase7_evaluation,
    write_sanitized_report_artifacts,
)
from app.repositories.postgres_repo import PostgresCaseRepository
from tests.live.test_stage_a_supabase_persistence import _provision_and_login_user

pytestmark = pytest.mark.asyncio


async def test_phase7_live_rag_docintel_and_postgres_eval_persistence() -> None:
    """Execute live RAG (Gemini 1536-d) + DocIntel (Gemini Vision OCR) + persist to regready-ai."""
    settings = get_settings()
    if not settings.is_supabase_configured or not settings.is_llm_configured:
        pytest.skip("Supabase or Gemini live credentials unavailable.")

    adm_conn = open_tls_connection(settings, use_app_runtime=False)
    try:
        app_u = _provision_and_login_user(
            settings, adm_conn, label="phase7_app", role=UserRole.MSME_APPLICANT
        )
        rev_u = _provision_and_login_user(
            settings, adm_conn, label="phase7_rev", role=UserRole.REVIEWER
        )
        adm_u = _provision_and_login_user(
            settings, adm_conn, label="phase7_adm", role=UserRole.ADMIN
        )
    finally:
        adm_conn.close()

    p_app = AuthPrincipal(user_id=app_u.user_id, role=app_u.role)
    p_rev = AuthPrincipal(user_id=rev_u.user_id, role=rev_u.role)
    p_adm = AuthPrincipal(user_id=adm_u.user_id, role=adm_u.role)

    # Execute full Phase 7 harness with live Gemini embeddings (60 RAG queries) +
    # Gemini Vision OCR (30 DocIntel docs) while keeping voice human cohort honest (0).
    run = await run_unified_phase7_evaluation(
        live=True,
        run_label="Live Phase 7 Hosted Baseline Run",
        settings=settings,
        triggered_by=p_adm.user_id,
    )
    assert run.execution_mode == "live_provider_hybrid"
    assert run.total_cases == 249

    rag = run.metrics["suites"]["rag"]
    assert rag["vector_backend"] == "live_gemini_embeddings"
    guarded = rag["strategy_comparison"]["hybrid_citation_guard"]
    assert guarded["recall_at_3"] >= 0.85
    assert guarded["abstention_recall"] >= 0.85
    assert guarded["stale_source_leaks"] == 0
    assert guarded["cross_env_leaks"] == 0

    doc = run.metrics["suites"]["docintel"]
    assert doc["ocr_mode"] == "live_gemini_vision_ocr"
    assert doc["scanned_and_image_mean_cer"] is not None

    # Write sanitized JSON/CSV artifacts for repository documentation & inspection
    write_sanitized_report_artifacts(run)

    # Persist to hosted regready-ai via regready_app_runtime least-privilege role
    repo = PostgresCaseRepository(settings)
    with pytest.raises(UnauthorizedActionError):
        repo.save_evaluation_run(run, principal=p_app)
    with pytest.raises(UnauthorizedActionError):
        repo.save_evaluation_run(run, principal=p_rev)

    saved = repo.save_evaluation_run(run, principal=p_adm)
    assert saved.run_id == run.run_id
    assert len(saved.case_results) == 249

    # Cross-user check: applicant denied; reviewer inspects cleanly across fresh repo instance
    repo2 = PostgresCaseRepository(settings)
    with pytest.raises(UnauthorizedActionError):
        repo2.list_evaluation_runs(principal=p_app)
    fetched = repo2.get_evaluation_run(saved.run_id, principal=p_rev)
    assert fetched.run_id == saved.run_id
    assert fetched.dataset_sha256 == run.dataset_sha256
