"""PostgreSQL 17 CI integration tests for Phase 7 evaluation_runs persistence & RLS."""

from __future__ import annotations

import os

import psycopg
import pytest

from app.core.exceptions import UnauthorizedActionError
from app.modules.evaluation_harness.runner import run_unified_phase7_evaluation
from app.repositories.postgres_repo import PostgresCaseRepository
from tests.db_integration.test_postgres17_0006_runtime import _pg_settings, _seed_auth_users
from tests.db_integration.test_postgres17_0008_auth_compat import open_tls_connection_for_url

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_PG17_FRESH_URL"),
    reason="Disposable PostgreSQL 17 integration URLs (TEST_PG17_FRESH_URL) not configured.",
)


@pytest.mark.asyncio
async def test_phase7_evaluation_runs_persistence_rls_and_append_only_pg17() -> None:
    """Verify evaluation_runs & evaluation_case_results RLS, least privilege & survival in PG17."""
    settings = _pg_settings()
    adm_conn = open_tls_connection_for_url(settings, os.environ["TEST_PG17_FRESH_URL"])
    try:
        users = _seed_auth_users(adm_conn)
        with adm_conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    has_table_privilege(
                        'regready_app_runtime', 'public.evaluation_runs', 'SELECT'
                    ) AS run_sel,
                    has_table_privilege(
                        'regready_app_runtime', 'public.evaluation_runs', 'INSERT'
                    ) AS run_ins,
                    has_table_privilege(
                        'regready_app_runtime', 'public.evaluation_runs', 'UPDATE'
                    ) AS run_upd,
                    has_table_privilege(
                        'regready_app_runtime', 'public.evaluation_runs', 'DELETE'
                    ) AS run_del,
                    has_table_privilege(
                        'regready_app_runtime', 'public.evaluation_case_results', 'UPDATE'
                    ) AS case_upd
                """
            )
            privs = cur.fetchone()
            assert privs["run_sel"] is True
            assert privs["run_ins"] is True
            assert privs["run_upd"] is False
            assert privs["run_del"] is False
            assert privs["case_upd"] is False
    finally:
        adm_conn.close()

    repo = PostgresCaseRepository(settings)
    run = await run_unified_phase7_evaluation(
        suites=["regulatory", "pathdelta"],
        live=False,
        run_label="PG17 CI Phase 7 Eval Run",
        settings=settings,
        triggered_by=users["admin"].user_id,
    )

    # Applicant & Reviewer blocked from saving evaluation runs
    with pytest.raises(UnauthorizedActionError):
        repo.save_evaluation_run(run, principal=users["applicant_a"])
    with pytest.raises(UnauthorizedActionError):
        repo.save_evaluation_run(run, principal=users["reviewer_assigned"])

    # Admin saves run + case outcomes atomically via regready_app_runtime
    saved = repo.save_evaluation_run(run, principal=users["admin"])
    assert saved.run_id == run.run_id
    assert saved.total_cases == run.total_cases
    assert len(saved.case_results) == run.total_cases

    # Applicant denied read via repo + RLS; Reviewer reads cleanly across fresh repo instance
    repo2 = PostgresCaseRepository(settings)
    with pytest.raises(UnauthorizedActionError):
        repo2.list_evaluation_runs(principal=users["applicant_a"])

    rev_list = repo2.list_evaluation_runs(principal=users["reviewer_assigned"])
    assert any(r.run_id == saved.run_id for r in rev_list)

    # Direct regready_app_runtime UPDATE/DELETE on evaluation_runs is denied by DB grants
    rt_conn = open_tls_connection_for_url(settings, os.environ["TEST_PG17_FRESH_APP_URL"])
    try:
        with pytest.raises(psycopg.Error):
            with rt_conn.transaction():
                with rt_conn.cursor() as cur:
                    cur.execute(
                        "UPDATE public.evaluation_runs SET passed_cases = 0 WHERE id = %s",
                        (saved.run_id,),
                    )
    finally:
        rt_conn.close()
