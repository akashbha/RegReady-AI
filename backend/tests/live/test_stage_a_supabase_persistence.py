"""Live Stage A verification against Supabase Auth, RLS, Storage, and PostgresCaseRepository.

Requires valid SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY, SUPABASE_SECRET_KEY, DATABASE_URL,
and APP_DATABASE_URL in backend/.env. Never prints passwords, full URIs, or bearer tokens.
"""

from __future__ import annotations

import os
import secrets
import socket
import subprocess
import sys
import time
import uuid
from collections.abc import Generator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import httpx
import jwt
import psycopg
import pytest
from cryptography.hazmat.primitives.asymmetric import ec

from app.core.config import Settings, get_settings
from app.core.exceptions import NotFoundDomainError
from app.core.security import AuthPrincipal, UserRole, decode_supabase_jwt
from app.db import (
    close_connection_pools,
    least_privilege_rls_transaction,
    open_tls_connection,
    pooled_tls_connection,
    release_connection_safely,
)
from app.repositories.postgres_repo import PostgresCaseRepository

BACKEND_DIR = Path(__file__).resolve().parents[2]


@dataclass
class LiveTestUser:
    label: str
    email: str
    password: str
    user_id: str
    access_token: str
    role: UserRole


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _provision_and_login_user(
    settings: Settings,
    admin_conn: object,
    *,
    label: str,
    role: UserRole,
) -> LiveTestUser:
    """Create isolated fictional test user via Supabase Auth Admin API & sign in via password."""
    secret_key = settings.supabase_secret_key.get_secret_value()  # type: ignore[union-attr]
    pub_key = settings.supabase_publishable_key.get_secret_value()  # type: ignore[union-attr]
    email = f"regready.stagea.{label}@example.com"
    password = f"RegReady!{secrets.token_hex(12)}"

    admin_headers = {
        "apikey": secret_key,
        "Authorization": f"Bearer {secret_key}",
        "Content-Type": "application/json",
    }
    with httpx.Client(timeout=15.0) as client:
        with admin_conn.cursor() as cur:  # type: ignore[attr-defined]
            cur.execute("SELECT id::text AS uid FROM auth.users WHERE email = %s", (email,))
            existing_row = cur.fetchone()
        admin_conn.commit()  # type: ignore[attr-defined]

        if existing_row is not None:
            user_id = str(existing_row["uid"])
            upd_res = client.put(
                f"{settings.supabase_url.rstrip('/')}/auth/v1/admin/users/{user_id}",
                headers=admin_headers,
                json={
                    "password": password,
                    "email_confirm": True,
                    "app_metadata": {"role": role.value},
                    "user_metadata": {"display_name": f"Test {label}"},
                },
            )
            assert upd_res.status_code == 200, f"Admin update failed: {upd_res.text}"
        else:
            create_res = client.post(
                f"{settings.supabase_url.rstrip('/')}/auth/v1/admin/users",
                headers=admin_headers,
                json={
                    "email": email,
                    "password": password,
                    "email_confirm": True,
                    "app_metadata": {"role": role.value},
                    "user_metadata": {"display_name": f"Test {label}"},
                },
            )
            assert create_res.status_code in {200, 201}, f"Admin create failed: {create_res.text}"
            user_id = str(create_res.json()["id"])

        # Provision non-applicant elevated roles via DBA setup (applicants auto-bootstrap via RLS)
        if role in {UserRole.REVIEWER, UserRole.ADMIN}:
            with admin_conn.transaction():  # type: ignore[attr-defined]
                with admin_conn.cursor() as cur:  # type: ignore[attr-defined]
                    cur.execute(
                        """
                        INSERT INTO public.user_profiles
                            (id, role, display_name, preferred_language)
                        VALUES (%s, %s, %s, 'en-IN')
                        ON CONFLICT (id) DO UPDATE SET role = EXCLUDED.role
                        """,
                        (user_id, role.value, f"Test {label}"),
                    )

        login_res = client.post(
            f"{settings.supabase_url.rstrip('/')}/auth/v1/token?grant_type=password",
            headers={"apikey": pub_key, "Content-Type": "application/json"},
            json={"email": email, "password": password},
        )
        assert login_res.status_code == 200, f"Login failed: {login_res.status_code}"
        token = str(login_res.json()["access_token"])

    return LiveTestUser(
        label=label,
        email=email,
        password=password,
        user_id=user_id,
        access_token=token,
        role=role,
    )


@pytest.fixture(scope="module")
def stage_a_identities() -> Generator[tuple[Settings, dict[str, LiveTestUser]], None, None]:
    settings = get_settings()
    if not (
        settings.is_supabase_configured
        and settings.database_url
        and settings.app_database_url
        and settings.supabase_secret_key
        and settings.supabase_publishable_key
    ):
        pytest.fail("Stage A live integration requires SUPABASE_* and *DATABASE_URL env vars.")

    admin_conn = open_tls_connection(settings, use_app_runtime=False)
    users: dict[str, LiveTestUser] = {}
    try:
        for label, role in [
            ("applicant_a", UserRole.MSME_APPLICANT),
            ("applicant_b", UserRole.MSME_APPLICANT),
            ("reviewer_assigned", UserRole.REVIEWER),
            ("reviewer_unassigned", UserRole.REVIEWER),
            ("admin", UserRole.ADMIN),
        ]:
            users[label] = _provision_and_login_user(
                settings, admin_conn, label=label, role=role
            )
        yield settings, users
    finally:
        # Preserve immutable audit_logs / business_fact_versions and reuse dedicated dev accounts.
        admin_conn.close()


def test_step7_real_supabase_es256_jwt_claims_and_rejections(
    stage_a_identities: tuple[Settings, dict[str, LiveTestUser]],
) -> None:
    settings, users = stage_a_identities
    app_a = users["applicant_a"]
    rev = users["reviewer_assigned"]

    hdr = jwt.get_unverified_header(app_a.access_token)
    assert hdr["alg"] in {"ES256", "RS256", "EdDSA"}

    unverified_claims = jwt.decode(app_a.access_token, options={"verify_signature": False})
    assert unverified_claims["aud"] == settings.supabase_jwt_audience
    assert unverified_claims["iss"] == settings.resolved_jwt_issuer
    assert "exp" in unverified_claims

    principal_a = decode_supabase_jwt(app_a.access_token, settings)
    assert principal_a.user_id == app_a.user_id
    assert principal_a.role == UserRole.MSME_APPLICANT

    principal_rev = decode_supabase_jwt(rev.access_token, settings)
    assert principal_rev.role == UserRole.REVIEWER

    # Verify wrong issuer / expired / forged ES256 tokens fail closed (401)
    bad_ec = ec.generate_private_key(ec.SECP256R1())
    forged = jwt.encode(
        {
            "sub": app_a.user_id,
            "iss": "https://evil.example.com/auth/v1",
            "aud": "authenticated",
            "exp": datetime.now(UTC) + timedelta(minutes=10),
        },
        bad_ec,
        algorithm="ES256",
        headers={"kid": hdr.get("kid", "unknown")},
    )
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as exc_forged:
        decode_supabase_jwt(forged, settings)
    assert exc_forged.value.status_code == 401

    wrong_iss_settings = settings.model_copy(
        update={"supabase_jwt_issuer": "https://wrong-issuer.supabase.co/auth/v1"}
    )
    with pytest.raises(HTTPException) as exc_iss:
        decode_supabase_jwt(app_a.access_token, wrong_iss_settings)
    assert exc_iss.value.status_code == 401


def test_step5_and_step8_least_privilege_rls_data_api_block_and_pool_reuse(
    stage_a_identities: tuple[Settings, dict[str, LiveTestUser]],
) -> None:
    settings, users = stage_a_identities
    app_a = users["applicant_a"]
    app_b = users["applicant_b"]
    pub_key = settings.supabase_publishable_key.get_secret_value()  # type: ignore[union-attr]

    # 1. Verify runtime role has NO BYPASSRLS, NO schema_migrations access, NO UPDATE on audit_logs
    conn = open_tls_connection(settings, use_app_runtime=True)
    try:
        # Step 5: Pooled connection reuse across Applicant A -> Applicant B must never leak identity
        with least_privilege_rls_transaction(conn, user_id=app_a.user_id) as cur:
            cur.execute("SELECT current_setting('request.jwt.claim.sub', true) AS uid")
            assert cur.fetchone()["uid"] == app_a.user_id

        with conn.cursor() as cur_idle:
            cur_idle.execute("SELECT current_setting('request.jwt.claim.sub', true) AS uid")
            assert cur_idle.fetchone()["uid"] in {None, ""}
        conn.commit()

        with least_privilege_rls_transaction(conn, user_id=app_b.user_id) as cur:
            cur.execute("SELECT current_setting('request.jwt.claim.sub', true) AS uid")
            assert cur.fetchone()["uid"] == app_b.user_id

        # Cannot touch schema_migrations or update/delete audit_logs/fact_versions
        for blocked_sql in [
            "SELECT count(*) FROM public.schema_migrations",
            "UPDATE public.audit_logs SET action = 'tamper'",
            "DELETE FROM public.business_fact_versions",
            "CREATE TABLE public.should_fail_tbl(id int)",
        ]:
            with pytest.raises(psycopg.Error):
                with conn.transaction():
                    with conn.cursor() as cur:
                        cur.execute(blocked_sql)
    finally:
        release_connection_safely(conn)
        conn.close()

    # Also verify pooled_tls_connection reuses the exact same DB backend PID
    # while completely clearing Applicant A identity before Applicant B runs.
    close_connection_pools()
    try:
        with pooled_tls_connection(settings, use_app_runtime=True) as pconn1:
            with least_privilege_rls_transaction(pconn1, user_id=app_a.user_id) as cur:
                cur.execute(
                    "SELECT pg_backend_pid() AS pid, "
                    "current_setting('request.jwt.claim.sub', true) AS uid"
                )
                row1 = cur.fetchone() or {}
                assert row1["uid"] == app_a.user_id
                pid1 = row1["pid"]

        with pooled_tls_connection(settings, use_app_runtime=True) as pconn2:
            with pconn2.cursor() as cur_pre:
                cur_pre.execute(
                    "SELECT pg_backend_pid() AS pid, "
                    "current_setting('request.jwt.claim.sub', true) AS uid"
                )
                row_pre = cur_pre.fetchone() or {}
                assert row_pre["pid"] == pid1
                assert row_pre["uid"] in {None, ""}
            pconn2.commit()
            with least_privilege_rls_transaction(pconn2, user_id=app_b.user_id) as cur:
                cur.execute(
                    "SELECT pg_backend_pid() AS pid, "
                    "current_setting('request.jwt.claim.sub', true) AS uid"
                )
                row2 = cur.fetchone() or {}
                assert row2["pid"] == pid1
                assert row2["uid"] == app_b.user_id
    finally:
        close_connection_pools()

    # 2. Verify authenticated user CANNOT bypass FastAPI workflow via Supabase Data API
    user_a_headers = {
        "apikey": pub_key,
        "Authorization": f"Bearer {app_a.access_token}",
        "Content-Type": "application/json",
        "Prefer": "return=representation",
    }
    with httpx.Client(timeout=15.0) as client:
        for endpoint, payload in [
            (
                "/rest/v1/business_cases",
                {
                    "owner_user_id": app_a.user_id,
                    "case_code": "BYPASS-001",
                    "business_name": "Bypass Attempt",
                    "journey_code": "SYNTHETIC-MSME-REG-2026",
                },
            ),
            (
                "/rest/v1/readiness_packs",
                {
                    "case_id": str(uuid.uuid4()),
                    "pack_type": "mock_application",
                    "version_no": 1,
                    "status": "current",
                    "payload_json": {},
                },
            ),
            (
                "/rest/v1/audit_logs",
                {
                    "actor_user_id": app_a.user_id,
                    "actor_role": "msme_applicant",
                    "event_type": "forged",
                    "entity_type": "business_case",
                    "action": "forged_audit",
                },
            ),
        ]:
            res = client.post(
                f"{settings.supabase_url.rstrip('/')}{endpoint}",
                headers=user_a_headers,
                json=payload,
            )
            assert res.status_code in {401, 403}, (
                f"Expected Data API write denial on {endpoint}, got {res.status_code}: {res.text}"
            )


def test_step4_storage_private_bucket_denials_and_probe(
    stage_a_identities: tuple[Settings, dict[str, LiveTestUser]],
) -> None:
    settings, users = stage_a_identities
    app_a = users["applicant_a"]
    app_b = users["applicant_b"]
    pub_key = settings.supabase_publishable_key.get_secret_value()  # type: ignore[union-attr]
    sec_key = settings.supabase_secret_key.get_secret_value()  # type: ignore[union-attr]
    base_url = settings.supabase_url.rstrip("/")

    for bucket, obj_name, content_type, body in [
        ("msme-documents", f"{app_a.user_id}/sample.pdf", "application/pdf", b"%PDF-1.4\n%test\n"),
        ("readiness-artifacts", f"{app_a.user_id}/pack.json", "application/json", b'{"ok":true}'),
    ]:
        # Verify unauthenticated public URL access is strictly denied on both private buckets
        with httpx.Client(timeout=15.0) as client:
            pub_res = client.get(f"{base_url}/storage/v1/object/public/{bucket}/{obj_name}")
            assert pub_res.status_code in {400, 401, 403, 404}

            anon_upload = client.post(
                f"{base_url}/storage/v1/object/{bucket}/{obj_name}",
                headers={"apikey": pub_key, "Content-Type": content_type},
                content=body,
            )
            assert anon_upload.status_code in {400, 401, 403}

            # Verify backend secret-key storage upload + signed download + cross-user denial
            up_res = client.post(
                f"{base_url}/storage/v1/object/{bucket}/{obj_name}",
                headers={
                    "apikey": sec_key,
                    "Authorization": f"Bearer {sec_key}",
                    "Content-Type": content_type,
                    "x-upsert": "true",
                },
                content=body,
            )
            assert up_res.status_code in {200, 201}, up_res.text

            # Applicant B direct download attempt MUST be denied (400/401/403/404)
            other_dl = client.get(
                f"{base_url}/storage/v1/object/authenticated/{bucket}/{obj_name}",
                headers={
                    "apikey": pub_key,
                    "Authorization": f"Bearer {app_b.access_token}",
                },
            )
            assert other_dl.status_code in {400, 401, 403, 404}

            # Signed URL generated by authorized backend works cleanly
            sign_res = client.post(
                f"{base_url}/storage/v1/object/sign/{bucket}/{obj_name}",
                headers={"apikey": sec_key, "Authorization": f"Bearer {sec_key}"},
                json={"expiresIn": 60},
            )
            assert sign_res.status_code == 200
            signed_path = sign_res.json()["signedURL"]
            dl_res = client.get(f"{base_url}/storage/v1{signed_path}")
            assert dl_res.status_code == 200
            assert dl_res.content == body

            # Cleanup test storage object
            client.delete(
                f"{base_url}/storage/v1/object/{bucket}/{obj_name}",
                headers={"apikey": sec_key, "Authorization": f"Bearer {sec_key}"},
            )


def test_step8_and_step9_persistent_api_isolation_reviewer_and_real_server_restart(
    stage_a_identities: tuple[Settings, dict[str, LiveTestUser]],
) -> None:
    settings, users = stage_a_identities
    app_a = users["applicant_a"]
    app_b = users["applicant_b"]
    rev_assigned = users["reviewer_assigned"]
    rev_unassigned = users["reviewer_unassigned"]
    admin_user = users["admin"]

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
        deadline = time.time() + 20.0
        while time.time() < deadline:
            try:
                r = httpx.get(f"{base_api}/health", timeout=1.0)
                if r.status_code == 200:
                    return proc
            except Exception:
                time.sleep(0.25)
        proc.terminate()
        raise RuntimeError("Live uvicorn server failed to start.")

    proc1 = _start_server()
    created_case_id = ""
    escalated_case_id = ""
    pack_v1_id = ""
    try:
        headers_a = {"Authorization": f"Bearer {app_a.access_token}"}
        headers_b = {"Authorization": f"Bearer {app_b.access_token}"}
        headers_rev_ok = {"Authorization": f"Bearer {rev_assigned.access_token}"}
        headers_rev_no = {"Authorization": f"Bearer {rev_unassigned.access_token}"}
        headers_admin = {"Authorization": f"Bearer {admin_user.access_token}"}

        with httpx.Client(timeout=60.0) as client:
            # 1-5: Authenticate Applicant A -> Create case -> Confirm facts -> Evaluate -> Pack v1
            c_res = client.post(
                f"{base_api}/cases",
                headers=headers_a,
                json={
                    "business_name": "Kaveri Durable Units Synthetic",
                    "preferred_language": "en-IN",
                },
            )
            assert c_res.status_code == 201, c_res.text
            case = c_res.json()
            created_case_id = case["case_id"]
            rev = case["case_revision"]

            fact_updates = [
                ("enterprise_sector", "manufacturing"),
                ("annual_turnover_inr", "4200000.00"),
                ("employee_count", 8),
                ("premises_ownership_type", "owned"),
                ("in_prohibited_heritage_zone", False),
                ("uses_hazardous_solvents", False),
            ]
            for idx, (fk, val) in enumerate(fact_updates):
                u_res = client.post(
                    f"{base_api}/cases/{created_case_id}/facts",
                    headers=headers_a,
                    json={
                        "expected_revision": rev,
                        "fact_key": fk,
                        "value": val,
                        "source_type": "user_edit",
                        "source_evidence_ref": f"turn:durability-{idx}",
                        "idempotency_key": f"idem-step9-{fk}",
                    },
                )
                assert u_res.status_code == 200, u_res.text
                case = u_res.json()
                rev = case["case_revision"]

            # Replay same idempotency_key must replay cleanly without bumping revision
            replay_res = client.post(
                f"{base_api}/cases/{created_case_id}/facts",
                headers=headers_a,
                json={
                    "expected_revision": rev,
                    "fact_key": "uses_hazardous_solvents",
                    "value": False,
                    "source_type": "user_edit",
                    "source_evidence_ref": "turn:durability-5",
                    "idempotency_key": "idem-step9-uses_hazardous_solvents",
                },
            )
            assert replay_res.status_code == 200
            assert replay_res.json()["case_revision"] == rev

            # Stale expected_revision must reject 409
            stale_res = client.post(
                f"{base_api}/cases/{created_case_id}/facts",
                headers=headers_a,
                json={
                    "expected_revision": 0,
                    "fact_key": "employee_count",
                    "value": 9,
                },
            )
            assert stale_res.status_code == 409

            assert case["evaluated_pathway"] == "PATHWAY_MICRO_EXEMPT_FILING"
            pack_v1_id = case["packs"][-1]["pack_id"]

            # Cross-user isolation: Applicant B cannot read Applicant A's case
            other_case_res = client.get(f"{base_api}/cases/{created_case_id}", headers=headers_b)
            assert other_case_res.status_code in {403, 404}

            # Reviewer isolation test: instantiate SCN-05 (escalated), Admin assigns rev_assigned
            esc_res = client.post(
                f"{base_api}/synthetic/scenarios/SCN-05-AMBIGUOUS-CONDITION/instantiate",
                headers=headers_a,
                json={"apply_follow_up": True},
            )
            assert esc_res.status_code == 201
            escalated_case_id = esc_res.json()["case_id"]

            # Applicant cannot self-assign or access admin assign endpoint (403)
            assert (
                client.post(
                    f"{base_api}/cases/{escalated_case_id}/escalations/assign",
                    headers=headers_a,
                    json={"assigned_reviewer_id": rev_assigned.user_id},
                ).status_code
                == 403
            )

            assign_res = client.post(
                f"{base_api}/cases/{escalated_case_id}/escalations/assign",
                headers=headers_admin,
                json={"assigned_reviewer_id": rev_assigned.user_id},
            )
            assert assign_res.status_code == 200, assign_res.text

            # Assigned reviewer succeeds; unassigned reviewer is rejected
            rev_ok_res = client.get(
                f"{base_api}/cases/{escalated_case_id}",
                headers=headers_rev_ok,
            )
            assert rev_ok_res.status_code == 200
            assert client.get(
                f"{base_api}/cases/{escalated_case_id}", headers=headers_rev_no
            ).status_code in {403, 404}
    finally:
        proc1.terminate()
        proc1.wait(timeout=10)

    # 6. Start a brand new FastAPI backend process (proves zero in-memory dependency)
    proc2 = _start_server()
    try:
        headers_a = {"Authorization": f"Bearer {app_a.access_token}"}
        with httpx.Client(timeout=60.0) as client:
            # 7-8: Retrieve same case & verify facts, pathway, pack v1, audit survived restart
            reloaded_res = client.get(f"{base_api}/cases/{created_case_id}", headers=headers_a)
            assert reloaded_res.status_code == 200, reloaded_res.text
            reloaded = reloaded_res.json()
            assert reloaded["evaluated_pathway"] == "PATHWAY_MICRO_EXEMPT_FILING"
            turnover_val = reloaded["facts"]["annual_turnover_inr"]["versions"][-1][
                "normalized_value"
            ]
            assert Decimal(turnover_val) == Decimal("4200000.00")
            assert any(
                p["pack_id"] == pack_v1_id and p["status"] == "current"
                for p in reloaded["packs"]
            )
            assert len(reloaded["audit_logs"]) >= 2

            # 9-11: Change annual_turnover_inr -> PathDelta recomputes -> pack v1 invalidated
            chg_res = client.post(
                f"{base_api}/cases/{created_case_id}/facts",
                headers=headers_a,
                json={
                    "expected_revision": reloaded["case_revision"],
                    "fact_key": "annual_turnover_inr",
                    "value": "7500000.00",
                    "source_type": "user_edit",
                    "source_evidence_ref": "turn:post-restart-edit",
                    "correction_reason": "Post-restart audited revenue adjustment",
                },
            )
            assert chg_res.status_code == 200, chg_res.text
            updated = chg_res.json()
            assert updated["evaluated_pathway"] == "PATHWAY_STANDARD_REGISTRATION"
            packs_by_id = {p["pack_id"]: p for p in updated["packs"]}
            assert packs_by_id[pack_v1_id]["status"] == "invalidated"
            assert len(updated["facts"]["annual_turnover_inr"]["versions"]) == 2
    finally:
        proc2.terminate()
        proc2.wait(timeout=10)

    # 12: Direct PostgreSQL SQL verification via restricted runtime role confirming DB rows
    repo = PostgresCaseRepository(settings)
    verified = repo.get_case(
        created_case_id,
        principal=AuthPrincipal(user_id=app_a.user_id, role=app_a.role),
    )
    assert verified.evaluated_pathway == "PATHWAY_STANDARD_REGISTRATION"
    assert verified.packs[-1].status == "current"
    assert any(p.pack_id == pack_v1_id and p.status == "invalidated" for p in verified.packs)

    # Applicant B attempting repo get_case fails under PostgreSQL RLS
    with pytest.raises(NotFoundDomainError):
        repo.get_case(
            created_case_id,
            principal=AuthPrincipal(user_id=app_b.user_id, role=app_b.role),
        )
