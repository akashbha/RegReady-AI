"""Offline security & authorization tests for FastAPI-controlled private document storage."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.adapters.storage import (
    DevInMemoryPrivateStorageAdapter,
    build_case_document_object_path,
    get_private_storage_adapter,
    reset_dev_memory_storage,
)
from app.core.config import Settings, get_settings
from app.core.exceptions import InvalidUploadError, ProviderUnconfiguredError
from app.core.security import redact_secrets
from app.main import create_app
from app.repositories import reset_dev_memory_repository

_TEST_SIGNING_KEY = "test-storage-authz-signing-key-32-bytes"  # noqa: S105


def _make_settings() -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        dev_repository_mode="memory",
        dev_auth_jwt_secret=SecretStr(_TEST_SIGNING_KEY),
        synthetic_fixtures_enabled=True,
        organizer_journey_confirmed=False,
    )


def _mint_jwt(user_id: str, role: str) -> str:
    return jwt.encode(
        {
            "sub": user_id,
            "aud": "authenticated",
            "app_metadata": {"role": role},
            "exp": datetime.now(UTC) + timedelta(minutes=15),
        },
        _TEST_SIGNING_KEY,
        algorithm="HS256",
    )


@pytest.fixture
def isolated_client():
    reset_dev_memory_repository()
    reset_dev_memory_storage()
    settings = _make_settings()
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    with TestClient(app) as client:
        yield client, settings
    reset_dev_memory_repository()
    reset_dev_memory_storage()


def test_server_path_construction_rejects_traversal_and_enforces_scope() -> None:
    owner_id = str(uuid.uuid4())
    case_id = str(uuid.uuid4())
    doc_id = str(uuid.uuid4())
    safe = build_case_document_object_path(
        owner_user_id=owner_id,
        case_id=case_id,
        document_id=doc_id,
        safe_filename="turnover ledger (2026).pdf",
    )
    assert safe == f"{owner_id}/{case_id}/{doc_id}/turnover_ledger__2026_.pdf"

    for evil_name in [
        "../secret.pdf",
        "subdir/file.pdf",
        r"subdir\file.pdf",
        "%2e%2e/secret.pdf",
        "bad\x00.pdf",
    ]:
        with pytest.raises(InvalidUploadError):
            build_case_document_object_path(
                owner_user_id=owner_id,
                case_id=case_id,
                document_id=doc_id,
                safe_filename=evil_name,
            )


def test_signed_url_redaction_and_fail_closed_storage_adapter() -> None:
    leaked = (
        "Failed calling https://proj.supabase.co/storage/v1/object/sign/msme-documents/x.pdf"
        "?token=eyJhbGciOiJIUzI1NiJ9.secretpayload.sig&other=1"
    )
    cleaned = redact_secrets(leaked, _make_settings())
    assert "secretpayload" not in cleaned
    assert "?token=[REDACTED]&other=1" in cleaned

    unconfigured = Settings(
        _env_file=None,
        app_env="development",
        dev_repository_mode="memory",
        supabase_url="https://proj.supabase.co",
        supabase_publishable_key=SecretStr("sb_publishable_dummy_key_val"),
        supabase_secret_key=None,
    )
    # Fail closed even when DEV_REPOSITORY_MODE=memory if Supabase URL is configured
    storage = get_private_storage_adapter(unconfigured)
    with pytest.raises(ProviderUnconfiguredError):
        storage.upload_object(
            bucket="msme-documents",
            object_path="a/b/c/f.pdf",
            content=b"%PDF-1.4\n",
            content_type="application/pdf",
        )


def test_upload_authz_cross_case_substitution_reviewer_removal_and_db_cleanup(
    isolated_client,
) -> None:
    client, settings = isolated_client
    app_a = str(uuid.uuid4())
    app_b = str(uuid.uuid4())
    rev_ok = str(uuid.uuid4())
    rev_no = str(uuid.uuid4())
    admin_id = str(uuid.uuid4())

    h_a = {"Authorization": f"Bearer {_mint_jwt(app_a, 'msme_applicant')}"}
    h_b = {"Authorization": f"Bearer {_mint_jwt(app_b, 'msme_applicant')}"}
    h_rev_ok = {"Authorization": f"Bearer {_mint_jwt(rev_ok, 'reviewer')}"}
    h_rev_no = {"Authorization": f"Bearer {_mint_jwt(rev_no, 'reviewer')}"}
    h_admin = {"Authorization": f"Bearer {_mint_jwt(admin_id, 'admin')}"}

    # 1. Applicant A creates escalated SCN-05 case; Applicant B creates own Case B
    res_a = client.post(
        "/api/v1/synthetic/scenarios/SCN-05-AMBIGUOUS-CONDITION/instantiate",
        headers=h_a,
        json={"apply_follow_up": True},
    )
    assert res_a.status_code == 201
    case_a = res_a.json()
    case_a_id = case_a["case_id"]
    rev_a = case_a["case_revision"]

    res_b = client.post(
        "/api/v1/cases",
        headers=h_b,
        json={"business_name": "Applicant B Synthetic", "preferred_language": "en-IN"},
    )
    assert res_b.status_code == 201
    case_b_id = res_b.json()["case_id"]

    # 2. Invalid MIME / spoofed magic bytes / traversal filename rejected BEFORE storage
    bad_upload = client.post(
        f"/api/v1/cases/{case_a_id}/files/upload",
        headers=h_a,
        data={"expected_revision": str(rev_a), "document_type": "synthetic_turnover_ledger"},
        files={"file": ("spoof.pdf", b"MZ-NOT-A-PDF", "application/pdf")},
    )
    assert bad_upload.status_code == 400
    assert len(get_private_storage_adapter(settings)._objects) == 0  # type: ignore[attr-defined]

    trav_upload = client.post(
        f"/api/v1/cases/{case_a_id}/files/upload",
        headers=h_a,
        data={"expected_revision": str(rev_a), "document_type": "synthetic_turnover_ledger"},
        files={"file": ("../escape.pdf", b"%PDF-1.4\n%ok\n", "application/pdf")},
    )
    assert trav_upload.status_code == 400

    # 3. Applicant B and Assigned Reviewer CANNOT upload into Applicant A's case (403)
    assert (
        client.post(
            f"/api/v1/cases/{case_a_id}/files/upload",
            headers=h_b,
            data={"expected_revision": str(rev_a), "document_type": "synthetic_turnover_ledger"},
            files={"file": ("b.pdf", b"%PDF-1.4\n%test\n", "application/pdf")},
        ).status_code
        == 403
    )

    # 4. Compensating cleanup on DB failure (e.g. stale revision or DB write crash):
    #    Test stale revision rejection leaves 0 blobs, and simulate DB save error mid-upload!
    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\n"
    stale_up = client.post(
        f"/api/v1/cases/{case_a_id}/files/upload",
        headers=h_a,
        data={"expected_revision": "0", "document_type": "synthetic_turnover_ledger"},
        files={"file": ("stale.pdf", pdf_bytes, "application/pdf")},
    )
    assert stale_up.status_code == 409
    assert len(get_private_storage_adapter(settings)._objects) == 0  # type: ignore[attr-defined]

    from app.services import DeterministicCaseService

    with pytest.MonkeyPatch.context() as mp:
        from app.repositories import InMemoryDevCaseRepository

        def _boom(*args, **kwargs):  # type: ignore[no-untyped-def]
            raise RuntimeError("Simulated PostgreSQL failure after storage write")

        mp.setattr(InMemoryDevCaseRepository, "save_case_with_revision_check", _boom)
        with pytest.raises(RuntimeError):
            svc = DeterministicCaseService(
                repo=InMemoryDevCaseRepository(),
                settings=settings,
            )
            # Direct service test ensures cleanup deletes uploaded object on DB crash
            from app.core.security import AuthPrincipal, UserRole
            from app.repositories import get_case_repository

            svc = DeterministicCaseService(repo=get_case_repository(settings), settings=settings)
            svc.upload_case_document(
                case_id=case_a_id,
                principal=AuthPrincipal(
                    user_id=app_a,
                    role=UserRole.MSME_APPLICANT,
                ),
                expected_revision=rev_a,
                document_type="synthetic_turnover_ledger",
                filename="rollback.pdf",
                mime_type="application/pdf",
                content=pdf_bytes,
                storage=get_private_storage_adapter(settings),
            )
    assert len(get_private_storage_adapter(settings)._objects) == 0  # type: ignore[attr-defined]

    # 5. Valid Applicant A upload succeeds, creates server-scoped path & audit log
    up_ok = client.post(
        f"/api/v1/cases/{case_a_id}/files/upload",
        headers=h_a,
        data={"expected_revision": str(rev_a), "document_type": "synthetic_turnover_ledger"},
        files={"file": ("turnover_2026.pdf", pdf_bytes, "application/pdf")},
    )
    assert up_ok.status_code == 201, up_ok.text
    doc_payload = up_ok.json()["document"]
    doc_id = doc_payload["document_id"]
    assert doc_payload["storage_object_path"] == f"{app_a}/{case_a_id}/{doc_id}/turnover_2026.pdf"
    assert isinstance(get_private_storage_adapter(settings), DevInMemoryPrivateStorageAdapter)
    assert len(get_private_storage_adapter(settings)._objects) == 1  # type: ignore[attr-defined]

    # 6. Cross-case document_id substitution by Applicant B is strictly blocked (404)
    assert client.get(f"/api/v1/cases/{case_b_id}/files/{doc_id}", headers=h_b).status_code == 404
    assert (
        client.post(
            f"/api/v1/cases/{case_b_id}/files/{doc_id}/download-url",
            headers=h_b,
            json={"expires_in_seconds": 30},
        ).status_code
        == 404
    )
    assert (
        client.get(f"/api/v1/cases/{case_b_id}/files/{doc_id}/download", headers=h_b).status_code
        == 404
    )

    # 7. Unassigned reviewer denied; Admin assigns -> allowed -> unassigns -> denied
    assert client.get(f"/api/v1/cases/{case_a_id}/files", headers=h_rev_no).status_code == 403
    assert (
        client.post(
            f"/api/v1/cases/{case_a_id}/files/{doc_id}/download-url",
            headers=h_rev_ok,
            json={"expires_in_seconds": 30},
        ).status_code
        == 403
    )

    assert (
        client.post(
            f"/api/v1/cases/{case_a_id}/escalations/assign",
            headers=h_admin,
            json={"assigned_reviewer_id": rev_ok},
        ).status_code
        == 200
    )

    # Assigned reviewer can now upload? No (write=True restricted to owner -> 403)!
    assert (
        client.post(
            f"/api/v1/cases/{case_a_id}/files/upload",
            headers=h_rev_ok,
            data={
                "expected_revision": str(up_ok.json()["case"]["case_revision"]),
                "document_type": "synthetic_turnover_ledger",
            },
            files={"file": ("rev.pdf", pdf_bytes, "application/pdf")},
        ).status_code
        == 403
    )
    # Assigned reviewer CAN read, issue <=60s signed URL, and proxy download
    assert client.get(f"/api/v1/cases/{case_a_id}/files", headers=h_rev_ok).status_code == 200
    sign_res = client.post(
        f"/api/v1/cases/{case_a_id}/files/{doc_id}/download-url",
        headers=h_rev_ok,
        json={"expires_in_seconds": 30},
    )
    assert sign_res.status_code == 200
    assert sign_res.json()["expires_in_seconds"] == 30

    dl_res = client.get(f"/api/v1/cases/{case_a_id}/files/{doc_id}/download", headers=h_rev_ok)
    assert dl_res.status_code == 200
    assert dl_res.content == pdf_bytes
    assert dl_res.headers["x-content-type-options"] == "nosniff"
    assert dl_res.headers["cache-control"] == "no-store"

    # Admin removes reviewer assignment -> access is revoked immediately!
    unassign_res = client.post(
        f"/api/v1/cases/{case_a_id}/escalations/assign",
        headers=h_admin,
        json={"assigned_reviewer_id": None},
    )
    assert unassign_res.status_code == 200
    assert (
        client.get(f"/api/v1/cases/{case_a_id}/files/{doc_id}", headers=h_rev_ok).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/v1/cases/{case_a_id}/files/{doc_id}/download-url",
            headers=h_rev_ok,
            json={"expires_in_seconds": 30},
        ).status_code
        == 403
    )
    dl_revoked = client.get(
        f"/api/v1/cases/{case_a_id}/files/{doc_id}/download",
        headers=h_rev_ok,
    )
    assert dl_revoked.status_code == 403

    # Audit log contains document actions without signed URL tokens
    audit_res = client.get(f"/api/v1/cases/{case_a_id}/audit", headers=h_a)
    assert audit_res.status_code == 200
    actions = [ev["action"] for ev in audit_res.json()]
    assert "document_uploaded" in actions
    assert "document_signed_url_issued" in actions
    assert "document_downloaded_proxy" in actions
    assert "token=dev-only" not in audit_res.text
