"""Integration tests for Phase 2 APIs, all 10 synthetic scenarios, RBAC, and concurrency."""

import secrets
from collections.abc import Generator

import jwt
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings, get_settings
from app.main import create_app
from app.modules.synthetic_journey import SYNTHETIC_DEMO_SCENARIOS
from app.repositories import reset_dev_memory_repository


@pytest.fixture
def phase2_client() -> Generator[tuple[TestClient, str], None, None]:
    reset_dev_memory_repository()
    signing_key = secrets.token_urlsafe(32)
    settings = Settings(
        _env_file=None,
        app_env="test",
        synthetic_fixtures_enabled=True,
        organizer_journey_confirmed=False,
        allow_synthetic_rules=True,
        dev_repository_mode="memory",
        dev_auth_jwt_secret=SecretStr(signing_key),
    )
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    with TestClient(app) as tc:
        yield tc, signing_key
    reset_dev_memory_repository()


def _make_token(signing_key: str, user_id: str, role: str = "msme_applicant") -> str:
    return jwt.encode(
        {"sub": user_id, "app_metadata": {"role": role}},
        signing_key,
        algorithm="HS256",
    )


def test_all_ten_synthetic_scenarios_produce_expected_outcomes(
    phase2_client: tuple[TestClient, str],
) -> None:
    tc, key = phase2_client
    headers = {"Authorization": f"Bearer {_make_token(key, 'applicant-scenarios')}"}

    for spec in SYNTHETIC_DEMO_SCENARIOS:
        res = tc.post(
            f"/api/v1/synthetic/scenarios/{spec.scenario_id}/instantiate",
            headers=headers,
            json={"apply_follow_up": True},
        )
        assert res.status_code == 201, f"{spec.scenario_id} failed: {res.text}"
        case = res.json()
        latest_pack = case["packs"][-1]
        assert latest_pack["readiness_outcome"] == spec.expected_outcome, spec.scenario_id
        assert case["evaluated_pathway"] == spec.expected_pathway, spec.scenario_id
        assert latest_pack["is_synthetic"] is True
        assert "NOT FOR OFFICIAL SUBMISSION" in latest_pack["synthetic_watermark"]


def test_fact_change_invalidates_stale_pack_and_records_delta_and_audit(
    phase2_client: tuple[TestClient, str],
) -> None:
    tc, key = phase2_client
    headers = {"Authorization": f"Bearer {_make_token(key, 'applicant-delta')}"}

    # Instantiate SCN-02 BEFORE follow-up (Micro pathway + pack created)
    res = tc.post(
        "/api/v1/synthetic/scenarios/SCN-02-FACT-CHANGE-DELTA/instantiate",
        headers=headers,
        json={"apply_follow_up": False},
    )
    assert res.status_code == 201
    case = res.json()
    assert case["evaluated_pathway"] == "PATHWAY_MICRO_EXEMPT_FILING"
    first_pack_id = case["packs"][-1]["pack_id"]
    assert case["packs"][-1]["status"] == "current"

    # Now update turnover past INR 50,00,000.00
    upd = tc.post(
        f"/api/v1/cases/{case['case_id']}/facts",
        headers=headers,
        json={
            "expected_revision": case["case_revision"],
            "fact_key": "annual_turnover_inr",
            "value": "7500000.00",
            "source_type": "user_edit",
            "source_evidence_ref": "turn:edit-1",
            "correction_reason": "Audited revenue exceeded 50 lakh",
            "idempotency_key": "idem-turn-75l",
        },
    )
    assert upd.status_code == 200
    updated = upd.json()
    assert updated["evaluated_pathway"] == "PATHWAY_STANDARD_REGISTRATION"
    assert updated["case_revision"] == case["case_revision"] + 1

    # Earlier pack must now be invalidated; latest pack current
    packs_by_id = {p["pack_id"]: p for p in updated["packs"]}
    assert packs_by_id[first_pack_id]["status"] == "invalidated"
    assert "Invalidated by" in packs_by_id[first_pack_id]["invalidated_reason"]
    assert updated["packs"][-1]["status"] == "current"

    # Latest PathDelta must capture pathway change & invalidated pack
    latest_delta = updated["delta_history"][-1]
    assert latest_delta["pathway_changed"] is True
    assert latest_delta["previous_pathway"] == "PATHWAY_MICRO_EXEMPT_FILING"
    assert latest_delta["new_pathway"] == "PATHWAY_STANDARD_REGISTRATION"
    assert first_pack_id in latest_delta["invalidated_pack_ids"]

    # Idempotent replay with exact identical payload keeps current state without increment
    replay = tc.post(
        f"/api/v1/cases/{case['case_id']}/facts",
        headers=headers,
        json={
            "expected_revision": case["case_revision"],
            "fact_key": "annual_turnover_inr",
            "value": "7500000.00",
            "source_type": "user_edit",
            "source_evidence_ref": "turn:edit-1",
            "correction_reason": "Audited revenue exceeded 50 lakh",
            "idempotency_key": "idem-turn-75l",
        },
    )
    assert replay.status_code == 200
    assert replay.json()["case_revision"] == updated["case_revision"]

    # Reusing same idempotency_key with a different payload must fail with 409 Conflict
    conflicting_reuse = tc.post(
        f"/api/v1/cases/{case['case_id']}/facts",
        headers=headers,
        json={
            "expected_revision": updated["case_revision"],
            "fact_key": "annual_turnover_inr",
            "value": "8500000.00",
            "source_type": "user_edit",
            "source_evidence_ref": "turn:edit-1",
            "idempotency_key": "idem-turn-75l",
        },
    )
    assert conflicting_reuse.status_code == 409
    assert conflicting_reuse.json()["error"]["code"] == "idempotency_payload_conflict"


def test_pre_voice_invariants_same_pathway_invalidation_evidence_resolution_and_approval_refusal(
    phase2_client: tuple[TestClient, str],
) -> None:
    tc, key = phase2_client
    headers = {"Authorization": f"Bearer {_make_token(key, 'applicant-invariants')}"}

    # 1. Start ready SCN-01 case (PATHWAY_MICRO_EXEMPT_FILING, ready_for_mock_preparation)
    res = tc.post(
        "/api/v1/synthetic/scenarios/SCN-01-NORMAL-PATHWAY/instantiate",
        headers=headers,
        json={"apply_follow_up": True},
    )
    assert res.status_code == 201
    case = res.json()
    assert case["packs"][-1]["readiness_outcome"] == "ready_for_mock_preparation"
    pack_v_before = case["packs"][-1]["pack_id"]

    # 2. Unauthorized official submission must be refused even when case is ready
    submit_res = tc.post(
        f"/api/v1/cases/{case['case_id']}/submit",
        headers=headers,
        json={"requested_action": "official_government_submission"},
    )
    assert submit_res.status_code == 403
    assert submit_res.json()["error"]["code"] == "unauthorized_action"
    audit_res = tc.get(f"/api/v1/cases/{case['case_id']}/audit", headers=headers)
    assert any(a["action"] == "official_submission_refused" for a in audit_res.json())

    # 3. Changing turnover 38L -> 45L keeps same pathway/ledger, yet MUST invalidate prior report
    same_path_edit = tc.post(
        f"/api/v1/cases/{case['case_id']}/facts",
        headers=headers,
        json={
            "expected_revision": case["case_revision"],
            "fact_key": "annual_turnover_inr",
            "value": "4500000.00",
            "source_type": "user_edit",
            "source_evidence_ref": "turn:turnover-adjust",
            "correction_reason": "Revised estimate within Micro limit",
        },
    )
    assert same_path_edit.status_code == 200
    after = same_path_edit.json()
    assert after["evaluated_pathway"] == "PATHWAY_MICRO_EXEMPT_FILING"
    packs_map = {p["pack_id"]: p for p in after["packs"]}
    assert packs_map[pack_v_before]["status"] == "invalidated"
    assert pack_v_before in after["delta_history"][-1]["invalidated_pack_ids"]

    # 4. Deny manual documentary claims before looking up any supplied reference.
    bad_ev = tc.post(
        f"/api/v1/cases/{case['case_id']}/facts",
        headers=headers,
        json={
            "expected_revision": after["case_revision"],
            "fact_key": "annual_turnover_inr",
            "value": "4600000.00",
            "source_type": "document",
            "source_evidence_ref": "doc:nonexistent-doc-id",
            "verification_status": "evidence_supported",
        },
    )
    assert bad_ev.status_code == 403
    assert bad_ev.json()["error"]["code"] == "unauthorized_action"


def test_optimistic_concurrency_409_and_cross_user_403_isolation(
    phase2_client: tuple[TestClient, str],
) -> None:
    tc, key = phase2_client
    owner_headers = {"Authorization": f"Bearer {_make_token(key, 'owner-user-1')}"}
    other_headers = {"Authorization": f"Bearer {_make_token(key, 'other-user-2')}"}

    created = tc.post(
        "/api/v1/cases",
        headers=owner_headers,
        json={"business_name": "Synthetic Isolation Test Unit", "preferred_language": "en-IN"},
    )
    assert created.status_code == 201
    case_id = created.json()["case_id"]
    rev0 = created.json()["case_revision"]

    # First valid update advances revision 0 -> 1
    first = tc.post(
        f"/api/v1/cases/{case_id}/facts",
        headers=owner_headers,
        json={
            "expected_revision": rev0,
            "fact_key": "employee_count",
            "value": 5,
        },
    )
    assert first.status_code == 200
    assert first.json()["case_revision"] == rev0 + 1

    # Stale update using rev0 must fail with 409 Conflict
    stale = tc.post(
        f"/api/v1/cases/{case_id}/facts",
        headers=owner_headers,
        json={
            "expected_revision": rev0,
            "fact_key": "employee_count",
            "value": 25,
        },
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "revision_conflict"

    # Cross-user access must return 403 Forbidden
    for endpoint in [
        f"/api/v1/cases/{case_id}",
        f"/api/v1/cases/{case_id}/facts",
        f"/api/v1/cases/{case_id}/ledger",
        f"/api/v1/cases/{case_id}/readiness",
    ]:
        forbidden_get = tc.get(endpoint, headers=other_headers)
        assert forbidden_get.status_code == 403

    forbidden_post = tc.post(
        f"/api/v1/cases/{case_id}/facts",
        headers=other_headers,
        json={"expected_revision": rev0 + 1, "fact_key": "employee_count", "value": 99},
    )
    assert forbidden_post.status_code == 403


def test_production_mode_fails_closed_without_persistence_and_blocks_synthetic() -> None:
    signing_key = secrets.token_urlsafe(32)
    prod_settings = Settings(
        _env_file=None,
        app_env="production",
        supabase_jwt_secret=SecretStr(signing_key),
        dev_repository_mode="memory",  # Must be ignored in production!
        allow_synthetic_rules=True,
    )
    app = create_app(prod_settings)
    app.dependency_overrides[get_settings] = lambda: prod_settings
    headers = {"Authorization": f"Bearer {_make_token(signing_key, 'prod-user')}"}

    with TestClient(app) as tc:
        cases_res = tc.get("/api/v1/cases", headers=headers)
        assert cases_res.status_code == 403
        assert cases_res.json()["error"]["code"] == "environment_isolation_violation"

        syn_res = tc.get("/api/v1/synthetic/scenarios", headers=headers)
        assert syn_res.status_code == 403
        assert syn_res.json()["error"]["code"] == "environment_isolation_violation"


def test_unauthenticated_case_requests_fail_closed(client: TestClient) -> None:
    assert client.get("/api/v1/cases").status_code == 401
    assert (
        client.get(
            "/api/v1/cases",
            headers={"Authorization": "Bearer any.fake.jwt"},
        ).status_code
        == 503
    )


def test_doc_evidence_contract_resolution_and_cross_case_rejection() -> None:
    import uuid

    from app.core.exceptions import DomainValidationError
    from app.core.security import AuthPrincipal, UserRole
    from app.modules.business_context import (
        ConfirmationStatus,
        FactUpdateInput,
        FactVerificationStatus,
    )
    from app.repositories import CaseDocumentRecord, InMemoryDevCaseRepository
    from app.services import DeterministicCaseService

    settings = Settings(
        _env_file=None,
        app_env="test",
        synthetic_fixtures_enabled=True,
        organizer_journey_confirmed=False,
        allow_synthetic_rules=True,
        dev_repository_mode="memory",
    )
    repo = InMemoryDevCaseRepository()
    svc = DeterministicCaseService(repo=repo, settings=settings)
    p_a = AuthPrincipal(user_id=str(uuid.uuid4()), role=UserRole.MSME_APPLICANT)
    p_b = AuthPrincipal(user_id=str(uuid.uuid4()), role=UserRole.MSME_APPLICANT)

    case_a = svc.create_case(principal=p_a, business_name="Case A Co")
    case_b = svc.create_case(principal=p_b, business_name="Case B Co")
    doc_a = CaseDocumentRecord(
        document_id=str(uuid.uuid4()),
        case_id=case_a.case_id,
        uploaded_by=p_a.user_id,
        document_type="synthetic_turnover_ledger",
        original_filename="a.pdf",
        mime_type="application/pdf",
        file_size_bytes=512,
        storage_bucket="msme-documents",
        storage_object_path=f"{p_a.user_id}/{case_a.case_id}/a.pdf",
        sha256_hash="a" * 64,
        intake_status="extracted",
    )
    doc_b = CaseDocumentRecord(
        document_id=str(uuid.uuid4()),
        case_id=case_b.case_id,
        uploaded_by=p_b.user_id,
        document_type="synthetic_turnover_ledger",
        original_filename="b.pdf",
        mime_type="application/pdf",
        file_size_bytes=512,
        storage_bucket="msme-documents",
        storage_object_path=f"{p_b.user_id}/{case_b.case_id}/b.pdf",
        sha256_hash="b" * 64,
        intake_status="extracted",
    )
    case_a.documents.append(doc_a)
    case_a.case_revision += 1
    case_a = repo.save_case_with_revision_check(
        case_a, expected_revision=case_a.case_revision - 1, principal=p_a
    )
    case_b.documents.append(doc_b)
    case_b.case_revision += 1
    repo.save_case_with_revision_check(
        case_b, expected_revision=case_b.case_revision - 1, principal=p_b
    )

    # Cross-case or nonexistent storage_document_id cannot be registered
    with pytest.raises(DomainValidationError) as exc_cross:
        svc.register_evidence(
            case_id=case_a.case_id,
            principal=p_a,
            expected_revision=case_a.case_revision,
            evidence_type="synthetic_turnover_ledger",
            title="Cross-case attempt",
            evidence_id="ev-cross-1",
            storage_document_id=doc_b.document_id,
        )
    assert exc_cross.value.code == "cross_case_or_missing_document_reference"

    # Register valid Case A evidence linking doc_a under custom logical evidence_id
    case_a = svc.register_evidence(
        case_id=case_a.case_id,
        principal=p_a,
        expected_revision=case_a.case_revision,
        evidence_type="synthetic_turnover_ledger",
        title="Case A Ledger",
        evidence_id="ev-turnover-1",
        storage_document_id=doc_a.document_id,
    )

    # Raw doc:<document_id> bypassing evidence_id contract is rejected
    with pytest.raises(DomainValidationError) as exc_raw:
        svc.update_fact(
            case_id=case_a.case_id,
            principal=p_a,
            expected_revision=case_a.case_revision,
            update=FactUpdateInput(
                fact_key="annual_turnover_inr",
                value="4200000.00",
                source_evidence_ref=f"doc:{doc_a.document_id}",
                source_type="document",
                verification_status=FactVerificationStatus.EVIDENCE_SUPPORTED,
            ),
        )
    assert exc_raw.value.code == "missing_evidence_reference"

    # Authority boundary: user confirmation cannot masquerade as evidence_supported
    with pytest.raises(DomainValidationError):
        svc.update_fact(
            case_id=case_a.case_id,
            principal=p_a,
            expected_revision=case_a.case_revision,
            update=FactUpdateInput(
                fact_key="annual_turnover_inr",
                value="4200000.00",
                source_evidence_ref="turn:1",
                source_type="user_edit",
                confirmation_status=ConfirmationStatus.CONFIRMED,
                verification_status=FactVerificationStatus.EVIDENCE_SUPPORTED,
            ),
        )

    # Valid doc:<evidence_id> resolves storage_document_id into source_document_id cleanly
    case_a = svc.update_fact(
        case_id=case_a.case_id,
        principal=p_a,
        expected_revision=case_a.case_revision,
        update=FactUpdateInput(
            fact_key="annual_turnover_inr",
            value="4200000.00",
            source_evidence_ref="doc:ev-turnover-1",
            source_type="document",
            confirmation_status=ConfirmationStatus.CONFIRMED,
            verification_status=FactVerificationStatus.EVIDENCE_SUPPORTED,
        ),
    )
    ver = case_a.facts["annual_turnover_inr"].current_version()
    assert ver is not None
    assert ver.source_evidence_ref == "doc:ev-turnover-1"
    assert ver.source_document_id == doc_a.document_id
