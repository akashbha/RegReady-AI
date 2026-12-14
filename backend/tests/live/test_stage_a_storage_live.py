"""Live Stage A Supabase Storage authorization, expiry, overwrite, and DB integration tests."""

from __future__ import annotations

import secrets
import time
import uuid

import httpx
import pytest

from app.adapters.storage import SupabasePrivateStorageAdapter, build_case_document_object_path
from app.core.config import get_settings
from app.core.exceptions import ExternalProviderError
from app.core.security import AuthPrincipal, UserRole


def test_live_supabase_storage_signed_expiry_no_overwrite_and_default_deny() -> None:
    """Runs over HTTPS 443 against live Supabase Storage verifying private bucket controls."""
    settings = get_settings()
    if not (
        settings.is_supabase_configured
        and settings.supabase_secret_key
        and settings.supabase_publishable_key
    ):
        pytest.fail("Live Storage test requires SUPABASE_URL, PUBLISHABLE, and SECRET keys.")

    pub = settings.supabase_publishable_key.get_secret_value()
    base = settings.supabase_url.rstrip("/")
    storage = SupabasePrivateStorageAdapter(settings)

    owner_id = str(uuid.uuid4())
    case_id = str(uuid.uuid4())
    doc_id = str(uuid.uuid4())
    obj_path = build_case_document_object_path(
        owner_user_id=owner_id,
        case_id=case_id,
        document_id=doc_id,
        safe_filename="synthetic_stage_a_storage_probe.pdf",
    )
    payload = b"%PDF-1.4\n%RegReady synthetic storage probe\n"

    # 1. Server upload into private bucket succeeds; silent overwrite (x-upsert=false) is rejected
    storage.upload_object(
        bucket=settings.supabase_storage_docs_bucket,
        object_path=obj_path,
        content=payload,
        content_type="application/pdf",
    )
    try:
        with pytest.raises(ExternalProviderError):
            storage.upload_object(
                bucket=settings.supabase_storage_docs_bucket,
                object_path=obj_path,
                content=payload,
                content_type="application/pdf",
            )

        # 2. Direct unauthenticated public & anon reads are denied cleanly
        with httpx.Client(timeout=15.0) as client:
            pub_res = client.get(
                f"{base}/storage/v1/object/public/{settings.supabase_storage_docs_bucket}/{obj_path}"
            )
            assert pub_res.status_code in {400, 401, 403, 404}

            anon_res = client.get(
                f"{base}/storage/v1/object/authenticated/"
                f"{settings.supabase_storage_docs_bucket}/{obj_path}",
                headers={"apikey": pub, "Authorization": f"Bearer {pub}"},
            )
            assert anon_res.status_code in {400, 401, 403, 404}

            # 3. Backend proxy download returns exact uploaded bytes
            fetched = storage.download_object(
                bucket=settings.supabase_storage_docs_bucket,
                object_path=obj_path,
            )
            assert fetched.content == payload

            # 4. Short-lived signed URL (MIN_SIGNED_TTL=5s) downloads cleanly, then expires & fails
            signed = storage.create_signed_download_url(
                bucket=settings.supabase_storage_docs_bucket,
                object_path=obj_path,
                expires_in_seconds=5,
            )
            assert signed.expires_in_seconds == 5
            dl_ok = client.get(signed.signed_url)
            assert dl_ok.status_code == 200
            assert dl_ok.content == payload

            time.sleep(6.2)
            dl_expired = client.get(signed.signed_url)
            assert dl_expired.status_code in {400, 401, 403}
    finally:
        # 5. Cleanup leaves object removed
        storage.delete_object(
            bucket=settings.supabase_storage_docs_bucket,
            object_path=obj_path,
        )
    with pytest.raises(ExternalProviderError):
        storage.download_object(
            bucket=settings.supabase_storage_docs_bucket,
            object_path=obj_path,
        )


def test_live_storage_end_to_end_with_postgres_roles_and_reviewer_revocation() -> None:
    """Full live Auth + DB RLS + FastAPI Storage test (requires PostgreSQL TCP 5432 access)."""
    settings = get_settings()
    if not (
        settings.is_supabase_configured
        and settings.app_database_url
        and settings.database_url
    ):
        pytest.fail("Live DB+Storage test requires SUPABASE_* and *DATABASE_URL.")

    import psycopg

    from app.db import close_connection_pools, open_tls_connection
    from app.repositories.postgres_repo import PostgresCaseRepository
    from app.services import DeterministicCaseService

    try:
        admin_conn = open_tls_connection(settings, use_app_runtime=False, connect_timeout=6)
    except psycopg.OperationalError as exc:
        pytest.fail(
            f"Live PostgreSQL port 5432 unreachable from current network ({type(exc).__name__})."
        )

    sec = settings.supabase_secret_key.get_secret_value()  # type: ignore[union-attr]
    pub = settings.supabase_publishable_key.get_secret_value()  # type: ignore[union-attr]
    base = settings.supabase_url.rstrip("/")
    storage = SupabasePrivateStorageAdapter(settings)
    repo = PostgresCaseRepository(settings)
    svc = DeterministicCaseService(repo=repo, settings=settings)

    users: dict[str, AuthPrincipal] = {}
    with httpx.Client(timeout=15.0) as client:
        try:
            for label, role in [
                ("applicant_a", UserRole.MSME_APPLICANT),
                ("applicant_b", UserRole.MSME_APPLICANT),
                ("reviewer_assigned", UserRole.REVIEWER),
                ("reviewer_unassigned", UserRole.REVIEWER),
                ("admin", UserRole.ADMIN),
            ]:
                email = f"regready.stagea.{label}@example.com"
                pw = f"RegReady!{secrets.token_hex(12)}"
                with admin_conn.cursor() as cur:
                    cur.execute("SELECT id::text AS uid FROM auth.users WHERE email = %s", (email,))
                    row = cur.fetchone()
                admin_conn.commit()
                if row:
                    uid = str(row["uid"])
                    client.put(
                        f"{base}/auth/v1/admin/users/{uid}",
                        headers={"apikey": sec, "Authorization": f"Bearer {sec}"},
                        json={
                            "password": pw,
                            "email_confirm": True,
                            "app_metadata": {"role": role.value},
                        },
                    )
                else:
                    cr = client.post(
                        f"{base}/auth/v1/admin/users",
                        headers={"apikey": sec, "Authorization": f"Bearer {sec}"},
                        json={
                            "email": email,
                            "password": pw,
                            "email_confirm": True,
                            "app_metadata": {"role": role.value},
                        },
                    )
                    uid = str(cr.json()["id"])
                tok_r = client.post(
                    f"{base}/auth/v1/token?grant_type=password",
                    headers={"apikey": pub},
                    json={"email": email, "password": pw},
                )
                assert tok_r.status_code == 200
                users[label] = AuthPrincipal(user_id=uid, role=role)
        finally:
            admin_conn.close()

    try:
        case_a = svc.instantiate_synthetic_scenario(
            scenario_id="SCN-05-AMBIGUOUS-CONDITION",
            principal=users["applicant_a"],
            apply_follow_up=True,
        )
        pdf_bytes = b"%PDF-1.4\n%Live Stage A Doc\n"
        case_b = svc.create_case(
            principal=users["applicant_b"],
            business_name="Applicant B Live Isolation",
            preferred_language="en-IN",
        )
        updated_a, doc = svc.upload_case_document(
            case_id=case_a.case_id,
            principal=users["applicant_a"],
            expected_revision=case_a.case_revision,
            document_type="synthetic_turnover_ledger",
            filename="live_ledger.pdf",
            mime_type="application/pdf",
            content=pdf_bytes,
            storage=storage,
        )
        try:
            from app.core.exceptions import NotFoundDomainError

            # Applicant B cross-user & cross-case document_id substitution rejected under RLS
            with pytest.raises(NotFoundDomainError):
                svc.get_case_document(
                    case_id=case_a.case_id,
                    document_id=doc.document_id,
                    principal=users["applicant_b"],
                )
            with pytest.raises(NotFoundDomainError):
                svc.get_case_document(
                    case_id=case_b.case_id,
                    document_id=doc.document_id,
                    principal=users["applicant_b"],
                )
            # Unassigned reviewer rejected under RLS
            with pytest.raises(NotFoundDomainError):
                svc.get_case_document(
                    case_id=case_a.case_id,
                    document_id=doc.document_id,
                    principal=users["reviewer_unassigned"],
                )

            # Assign reviewer -> allowed -> remove -> denied
            svc.assign_escalation_reviewer(
                case_id=case_a.case_id,
                principal=users["admin"],
                assigned_reviewer_id=users["reviewer_assigned"].user_id,
            )
            _, dl = svc.download_case_document_bytes(
                case_id=case_a.case_id,
                document_id=doc.document_id,
                principal=users["reviewer_assigned"],
                storage=storage,
            )
            assert dl.content == pdf_bytes
            svc.assign_escalation_reviewer(
                case_id=case_a.case_id,
                principal=users["admin"],
                assigned_reviewer_id=None,
            )
            with pytest.raises(NotFoundDomainError):
                svc.download_case_document_bytes(
                    case_id=case_a.case_id,
                    document_id=doc.document_id,
                    principal=users["reviewer_assigned"],
                    storage=storage,
                )
        finally:
            storage.delete_object(
                bucket=doc.storage_bucket,
                object_path=doc.storage_object_path,
            )
    finally:
        close_connection_pools()
