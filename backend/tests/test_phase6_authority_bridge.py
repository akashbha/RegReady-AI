"""Phase 6 comprehensive tests: AuthorityBridge lifecycle, dossier, RBAC, and failure recovery."""

from __future__ import annotations

import asyncio
import secrets
import threading
from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor

import jwt
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings, get_settings
from app.core.security import AuthPrincipal, UserRole
from app.main import create_app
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
from app.repositories import reset_dev_memory_repository
from app.repositories.knowledge_repo import (
    get_knowledge_repository,
    reset_dev_memory_knowledge_repository,
    seed_synthetic_knowledge_if_empty,
)


def _make_token(signing_key: str, user_id: str, role: str = "msme_applicant") -> str:
    return jwt.encode(
        {
            "sub": user_id,
            "role": "authenticated",
            "app_metadata": {"role": role},
            "aud": "authenticated",
            "iss": "https://test.supabase.co/auth/v1",
        },
        signing_key,
        algorithm="HS256",
    )


@pytest.fixture
def client() -> Generator[tuple[TestClient, dict[str, str], dict[str, str], Settings], None, None]:
    reset_dev_memory_repository()
    reset_dev_memory_knowledge_repository()
    signing_key = secrets.token_urlsafe(32)
    settings = Settings(
        _env_file=None,
        app_env="development",
        dev_repository_mode="memory",
        organizer_journey_confirmed=False,
        enable_synthetic_fixtures=True,
        supabase_jwt_secret=SecretStr(signing_key),
        sarvam_api_key=None,
        llm_api_key=None,
    )
    asyncio.run(
        seed_synthetic_knowledge_if_empty(
            get_knowledge_repository(settings),
            manifest=build_synthetic_rule_manifest(),
        )
    )
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: settings

    uids = {
        "applicant_a": "00000000-0000-4000-8000-000000000601",
        "applicant_b": "00000000-0000-4000-8000-000000000602",
        "reviewer_a": "00000000-0000-4000-8000-000000000603",
        "reviewer_b": "00000000-0000-4000-8000-000000000604",
        "admin": "00000000-0000-4000-8000-000000000605",
    }
    headers = {
        k: {"Authorization": f"Bearer {_make_token(signing_key, uid, role)}"}
        for k, uid, role in [
            ("applicant_a", uids["applicant_a"], "msme_applicant"),
            ("applicant_b", uids["applicant_b"], "msme_applicant"),
            ("reviewer_a", uids["reviewer_a"], "reviewer"),
            ("reviewer_b", uids["reviewer_b"], "reviewer"),
            ("admin", uids["admin"], "admin"),
        ]
    }
    with TestClient(app) as tc:
        yield tc, headers, uids, settings
    app.dependency_overrides.clear()
    reset_dev_memory_repository()
    reset_dev_memory_knowledge_repository()


def _create_case_with_ambiguous_escalation(
    tc: TestClient, headers: dict[str, dict[str, str]]
) -> dict:
    resp = tc.post(
        "/api/v1/synthetic/scenarios/SCN-08-HUMAN-INTERVENTION/instantiate",
        headers=headers["applicant_a"],
        json={"apply_follow_up": True},
    )
    assert resp.status_code == 201
    return resp.json()


def test_full_authority_bridge_lifecycle_rbac_and_restart_survival(client) -> None:
    tc, h, uids, settings = client
    case_data = _create_case_with_ambiguous_escalation(tc, h)
    case_id = case_data["case_id"]
    esc_id = case_data["escalations"][0]["escalation_id"]
    assert case_data["escalations"][0]["status"] == "open"
    assert case_data["escalations"][0]["dossier"] is not None
    # Sanitized dossier must exclude raw conversation transcripts
    dossier_dump = str(case_data["escalations"][0]["dossier"])
    assert "conversation_turns" not in dossier_dump

    # Duplicate active escalation of same trigger rejected
    dup_resp = tc.post(
        f"/api/v1/cases/{case_id}/escalations/request",
        headers=h["applicant_a"],
        json={
            "expected_revision": case_data["case_revision"],
            "trigger_reason": "ambiguous_requirement",
            "summary": "Duplicate ambiguity request",
        },
    )
    assert dup_resp.status_code == 422
    assert dup_resp.json()["error"]["code"] == "duplicate_active_escalation"

    # Applicant & unassigned reviewer are strictly denied reviewer queue & actions
    assert tc.get("/api/v1/reviewer/queue", headers=h["applicant_a"]).status_code == 403
    assert tc.get(f"/api/v1/reviewer/cases/{case_id}", headers=h["applicant_a"]).status_code == 403
    assert tc.get(f"/api/v1/reviewer/cases/{case_id}", headers=h["reviewer_a"]).status_code == 403
    assert tc.get(f"/api/v1/reviewer/cases/{case_id}", headers=h["applicant_b"]).status_code == 403
    assert tc.get("/api/v1/reviewer/queue", headers=h["reviewer_a"]).json()["total_count"] == 0

    # Admin sees unassigned escalation in queue
    admin_q = tc.get("/api/v1/reviewer/queue", headers=h["admin"])
    assert admin_q.status_code == 200
    assert admin_q.json()["total_count"] == 1

    # Non-admin cannot assign reviewers
    assert (
        tc.post(
            f"/api/v1/cases/{case_id}/escalations/assign",
            headers=h["reviewer_a"],
            json={"assigned_reviewer_id": uids["reviewer_a"]},
        ).status_code
        == 403
    )

    # Admin assigns Reviewer A (note: keep exact revision)
    assign_resp = tc.post(
        f"/api/v1/cases/{case_id}/escalations/assign",
        headers=h["admin"],
        json={
            "assigned_reviewer_id": uids["reviewer_a"],
            "escalation_id": esc_id,
            "expected_revision": case_data["case_revision"],
            "assignment_note": "Assigning synthetic reviewer A",
        },
    )
    assert assign_resp.status_code == 200
    rev = assign_resp.json()["case_revision"]

    # Spoofed actor fields rejected via strict extra="forbid"
    spoof_resp = tc.post(
        f"/api/v1/cases/{case_id}/escalations/{esc_id}/request-clarification",
        headers=h["reviewer_a"],
        json={
            "expected_revision": rev,
            "requested_questions": ["Confirm unit premises layout"],
            "reviewer_notes": "Need clarification.",
            "actor_user_id": uids["admin"],
        },
    )
    assert spoof_resp.status_code == 422

    # Reviewer A sees assigned queue; Reviewer B does not
    assert tc.get("/api/v1/reviewer/queue", headers=h["reviewer_a"]).json()["total_count"] == 1
    assert tc.get("/api/v1/reviewer/queue", headers=h["reviewer_b"]).json()["total_count"] == 0
    ws_resp = tc.get(f"/api/v1/reviewer/cases/{case_id}", headers=h["reviewer_a"])
    assert ws_resp.status_code == 200
    assert ws_resp.json()["dossiers"][0]["case_code"] == case_data["case_code"]

    # Reviewer A requests clarification -> returned_to_user
    clar_orig_rev = rev
    clar_resp = tc.post(
        f"/api/v1/cases/{case_id}/escalations/{esc_id}/request-clarification",
        headers=h["reviewer_a"],
        json={
            "expected_revision": clar_orig_rev,
            "requested_questions": ["Clarify whether processing occurs in an annex unit."],
            "reviewer_notes": "Synthetic clause requires premises clarification before review.",
            "idempotency_key": "clar-1",
        },
    )
    assert clar_resp.status_code == 200
    assert clar_resp.json()["escalation"]["status"] == "returned_to_user"
    rev = clar_resp.json()["case"]["case_revision"]
    dec_count_after_clar = len(clar_resp.json()["escalation"]["decision_history"])
    audit_count_after_clar = len(clar_resp.json()["case"]["audit_logs"])

    # Unassigned reviewer cannot abuse idempotency key for replay (auth before replay -> 403)
    assert (
        tc.post(
            f"/api/v1/cases/{case_id}/escalations/{esc_id}/request-clarification",
            headers=h["reviewer_b"],
            json={
                "expected_revision": clar_orig_rev,
                "requested_questions": ["Clarify whether processing occurs in an annex unit."],
                "reviewer_notes": "Synthetic clause requires premises clarification before review.",
                "idempotency_key": "clar-1",
            },
        ).status_code
        == 403
    )

    # Identical retry replays cleanly with its ORIGINAL expected_revision & zero duplicates
    clar_replay = tc.post(
        f"/api/v1/cases/{case_id}/escalations/{esc_id}/request-clarification",
        headers=h["reviewer_a"],
        json={
            "expected_revision": clar_orig_rev,
            "requested_questions": ["Clarify whether processing occurs in an annex unit."],
            "reviewer_notes": "Synthetic clause requires premises clarification before review.",
            "idempotency_key": "clar-1",
        },
    )
    assert clar_replay.status_code == 200
    assert clar_replay.json()["case"]["case_revision"] == rev
    assert len(clar_replay.json()["escalation"]["decision_history"]) == dec_count_after_clar
    assert len(clar_replay.json()["case"]["audit_logs"]) == audit_count_after_clar

    # Conflicting payload (or changed expected_revision) with same idempotency key returns 409
    clar_conflict = tc.post(
        f"/api/v1/cases/{case_id}/escalations/{esc_id}/request-clarification",
        headers=h["reviewer_a"],
        json={
            "expected_revision": clar_orig_rev,
            "requested_questions": ["Different tampered question"],
            "reviewer_notes": "Synthetic clause requires premises clarification before review.",
            "idempotency_key": "clar-1",
        },
    )
    assert clar_conflict.status_code == 409

    # Applicant B cannot respond to Applicant A's escalation
    assert (
        tc.post(
            f"/api/v1/cases/{case_id}/escalations/{esc_id}/respond",
            headers=h["applicant_b"],
            json={"expected_revision": rev, "clarification_response": "Hijack response"},
        ).status_code
        == 403
    )

    # Applicant A responds -> returned to in_review with PathDelta + decision log
    resp_ok = tc.post(
        f"/api/v1/cases/{case_id}/escalations/{esc_id}/respond",
        headers=h["applicant_a"],
        json={
            "expected_revision": rev,
            "clarification_response": (
                "Confirmed: synthetic spice blending shares primary premises."
            ),
        },
    )
    assert resp_ok.status_code == 200
    assert resp_ok.json()["escalation"]["status"] == "in_review"
    rev = resp_ok.json()["case"]["case_revision"]

    # Stale revision conflict rejected (409)
    stale_resp = tc.post(
        f"/api/v1/cases/{case_id}/escalations/{esc_id}/start-review",
        headers=h["reviewer_a"],
        json={"expected_revision": rev - 1, "reviewer_notes": "Stale click"},
    )
    assert stale_resp.status_code == 409

    # Fetch active SourceVault synthetic source for grounded resolution
    krepo = get_knowledge_repository(settings)
    admin_principal = AuthPrincipal(
        user_id=uids["admin"], role=UserRole.ADMIN, raw_claims={}
    )
    active_sources = krepo.list_sources(principal=admin_principal)
    active_src = next(s for s in active_sources if s.review_status == SourceReviewStatus.ACTIVE)

    # Unsupported positive resolution (missing source citation) rejected
    unsup_resp = tc.post(
        f"/api/v1/cases/{case_id}/escalations/{esc_id}/resolve",
        headers=h["reviewer_a"],
        json={
            "expected_revision": rev,
            "outcome": "clarification_provided_re_evaluate",
            "reviewer_notes": "Trying to clarify without any SourceVault reference.",
            "cited_source_ids": [],
        },
    )
    assert unsup_resp.status_code == 422
    assert unsup_resp.json()["error"]["code"] == "unsupported_reviewer_resolution"

    # Prohibited government/certification wording rejected
    prohibited_resp = tc.post(
        f"/api/v1/cases/{case_id}/escalations/{esc_id}/resolve",
        headers=h["reviewer_a"],
        json={
            "expected_revision": rev,
            "outcome": "clarification_provided_re_evaluate",
            "reviewer_notes": "Granted official approval and compliance certificate.",
            "cited_source_ids": [active_src.source_id],
        },
    )
    assert prohibited_resp.status_code == 422

    # Valid source-grounded resolution succeeds cleanly without respawning duplicate open escalation
    res_orig_rev = rev
    res_ok = tc.post(
        f"/api/v1/cases/{case_id}/escalations/{esc_id}/resolve",
        headers=h["reviewer_a"],
        json={
            "expected_revision": res_orig_rev,
            "outcome": "clarification_provided_re_evaluate",
            "reviewer_notes": (
                "Clarified synthetic premises scope per active SourceVault guidance; "
                "not an official certification."
            ),
            "cited_source_ids": [active_src.source_id],
            "recommended_next_steps": ["Inspect deterministic readiness report."],
            "idempotency_key": "resolve-1",
        },
    )
    assert res_ok.status_code == 200
    resolved_body = res_ok.json()
    assert resolved_body["escalation"]["status"] == "resolved"
    assert resolved_body["escalation"]["resolved_by"] == uids["reviewer_a"]
    assert len(resolved_body["case"]["escalations"]) == 1
    assert len(resolved_body["escalation"]["decision_history"]) >= 4
    rev = resolved_body["case"]["case_revision"]

    # Replay resolve with identical recommended_next_steps -> 200; changed next_steps -> 409
    res_replay = tc.post(
        f"/api/v1/cases/{case_id}/escalations/{esc_id}/resolve",
        headers=h["reviewer_a"],
        json={
            "expected_revision": res_orig_rev,
            "outcome": "clarification_provided_re_evaluate",
            "reviewer_notes": (
                "Clarified synthetic premises scope per active SourceVault guidance; "
                "not an official certification."
            ),
            "cited_source_ids": [active_src.source_id],
            "recommended_next_steps": ["Inspect deterministic readiness report."],
            "idempotency_key": "resolve-1",
        },
    )
    assert res_replay.status_code == 200
    assert res_replay.json()["case"]["case_revision"] == rev
    res_steps_conflict = tc.post(
        f"/api/v1/cases/{case_id}/escalations/{esc_id}/resolve",
        headers=h["reviewer_a"],
        json={
            "expected_revision": res_orig_rev,
            "outcome": "clarification_provided_re_evaluate",
            "reviewer_notes": (
                "Clarified synthetic premises scope per active SourceVault guidance; "
                "not an official certification."
            ),
            "cited_source_ids": [active_src.source_id],
            "recommended_next_steps": ["Tampered recommended step."],
            "idempotency_key": "resolve-1",
        },
    )
    assert res_steps_conflict.status_code == 409

    # Official submission still explicitly refused (403)
    assert (
        tc.post(
            f"/api/v1/cases/{case_id}/submit",
            headers=h["applicant_a"],
            json={"requested_action": "submit_official_application"},
        ).status_code
        == 403
    )

    # Reviewer cannot reopen resolved escalation; Admin CAN reopen
    assert (
        tc.post(
            f"/api/v1/cases/{case_id}/escalations/{esc_id}/reopen",
            headers=h["reviewer_a"],
            json={"expected_revision": rev, "reason": "Unauthorized reviewer reopen"},
        ).status_code
        == 403
    )
    reopen_ok = tc.post(
        f"/api/v1/cases/{case_id}/escalations/{esc_id}/reopen",
        headers=h["admin"],
        json={"expected_revision": rev, "reason": "Admin audit reopened for extra clause check"},
    )
    assert reopen_ok.status_code == 200
    assert reopen_ok.json()["escalation"]["status"] == "in_review"
    assert reopen_ok.json()["escalation"]["resolved_by"] is None
    assert reopen_ok.json()["escalation"]["resolved_at"] is None
    rev = reopen_ok.json()["case"]["case_revision"]

    # Complete reopened lifecycle: reassign to Reviewer B -> resolved again by Reviewer B
    reassign_b = tc.post(
        f"/api/v1/cases/{case_id}/escalations/assign",
        headers=h["admin"],
        json={
            "assigned_reviewer_id": uids["reviewer_b"],
            "escalation_id": esc_id,
            "expected_revision": rev,
            "assignment_note": "Reassigning reopened escalation to Reviewer B",
        },
    )
    assert reassign_b.status_code == 200
    rev = reassign_b.json()["case_revision"]
    # Reviewer A lost access immediately on reassignment
    assert tc.get(f"/api/v1/reviewer/cases/{case_id}", headers=h["reviewer_a"]).status_code == 403

    res_b = tc.post(
        f"/api/v1/cases/{case_id}/escalations/{esc_id}/resolve",
        headers=h["reviewer_b"],
        json={
            "expected_revision": rev,
            "outcome": "clarification_provided_re_evaluate",
            "reviewer_notes": "Second resolution by Reviewer B after admin reopen.",
            "cited_source_ids": [active_src.source_id],
            "recommended_next_steps": ["Proceed with synthetic readiness verification."],
        },
    )
    assert res_b.status_code == 200
    res_b_esc = res_b.json()["escalation"]
    assert res_b_esc["status"] == "resolved"
    assert res_b_esc["resolved_by"] == uids["reviewer_b"]
    resolved_history = [
        d for d in res_b_esc["decision_history"] if d["action_type"] == "resolved"
    ]
    assert [d["actor_user_id"] for d in resolved_history] == [
        uids["reviewer_a"],
        uids["reviewer_b"],
    ]
    rev = res_b.json()["case"]["case_revision"]

    # Reopen once more and unassign to test immediate revocation cleanly
    reopen_2 = tc.post(
        f"/api/v1/cases/{case_id}/escalations/{esc_id}/reopen",
        headers=h["admin"],
        json={"expected_revision": rev, "reason": "Reopen for revocation test"},
    )
    assert reopen_2.status_code == 200
    rev = reopen_2.json()["case"]["case_revision"]

    # Admin unassigns -> immediate access revocation for Reviewer B
    unassign_ok = tc.post(
        f"/api/v1/cases/{case_id}/escalations/assign",
        headers=h["admin"],
        json={
            "assigned_reviewer_id": None,
            "escalation_id": esc_id,
            "expected_revision": rev,
            "assignment_note": "Revoking access",
        },
    )
    assert unassign_ok.status_code == 200
    assert tc.get("/api/v1/reviewer/queue", headers=h["reviewer_a"]).json()["total_count"] == 0
    assert tc.get("/api/v1/reviewer/queue", headers=h["reviewer_b"]).json()["total_count"] == 0
    assert tc.get(f"/api/v1/reviewer/cases/{case_id}", headers=h["reviewer_b"]).status_code == 403

    # Simulated FastAPI restart: new app instance reading shared repository retains history
    app2 = create_app()
    app2.dependency_overrides[get_settings] = lambda: settings
    with TestClient(app2) as tc2:
        q2 = tc2.get(
            f"/api/v1/reviewer/queue?search={case_data['case_code']}",
            headers=h["admin"],
        )
        assert q2.status_code == 200
        assert len(q2.json()["items"]) == 1


def test_reviewer_cannot_override_unmet_mandatory_rule_or_blockers(client) -> None:
    tc, h, uids, _settings = client
    # Instantiate unmet prescribed condition scenario (SCN-06)
    unmet_case = tc.post(
        "/api/v1/synthetic/scenarios/SCN-06-UNMET-CONDITION/instantiate",
        headers=h["applicant_a"],
        json={"apply_follow_up": True},
    ).json()
    cid = unmet_case["case_id"]
    rev = unmet_case["case_revision"]

    req = tc.post(
        f"/api/v1/cases/{cid}/escalations/request",
        headers=h["applicant_a"],
        json={
            "expected_revision": rev,
            "trigger_reason": "unmet_condition",
            "summary": "Seeking help on unmet turnover condition.",
        },
    )
    assert req.status_code == 200
    esc_id = req.json()["escalation"]["escalation_id"]
    rev = req.json()["case"]["case_revision"]

    assigned = tc.post(
        f"/api/v1/cases/{cid}/escalations/assign",
        headers=h["admin"],
        json={"assigned_reviewer_id": uids["reviewer_a"], "expected_revision": rev},
    )
    rev = assigned.json()["case_revision"]

    # Reviewer tries to override unmet mandatory rule -> blocked!
    override_attempt = tc.post(
        f"/api/v1/cases/{cid}/escalations/{esc_id}/resolve",
        headers=h["reviewer_a"],
        json={
            "expected_revision": rev,
            "outcome": "evidence_accepted_continue",
            "reviewer_notes": "Trying to bypass unmet prescribed condition.",
            "cited_source_ids": [],
        },
    )
    assert override_attempt.status_code == 422
    assert override_attempt.json()["error"]["code"] == "unsupported_reviewer_resolution"

    # Confirming mandatory_condition_remains_unmet succeeds & stays non-certified
    confirm_unmet = tc.post(
        f"/api/v1/cases/{cid}/escalations/{esc_id}/resolve",
        headers=h["reviewer_a"],
        json={
            "expected_revision": rev,
            "outcome": "mandatory_condition_remains_unmet",
            "reviewer_notes": (
                "Confirmed mandatory threshold remains unmet; readiness stays incomplete."
            ),
        },
    )
    assert confirm_unmet.status_code == 200, confirm_unmet.text
    packs = confirm_unmet.json()["case"]["packs"]
    assert packs[-1]["readiness_outcome"] == "prescribed_requirement_unmet"


def test_source_isolation_blocks_non_runtime_citation_in_resolution(client) -> None:
    tc, h, uids, settings = client
    case_data = _create_case_with_ambiguous_escalation(tc, h)
    cid = case_data["case_id"]
    esc_id = case_data["escalations"][0]["escalation_id"]
    rev = case_data["case_revision"]

    assigned = tc.post(
        f"/api/v1/cases/{cid}/escalations/assign",
        headers=h["admin"],
        json={"assigned_reviewer_id": uids["reviewer_a"], "expected_revision": rev},
    )
    rev = assigned.json()["case_revision"]

    # Register non-runtime market research source; cannot be cited as runtime justification
    krepo = get_knowledge_repository(settings)
    admin_principal = AuthPrincipal(
        user_id=uids["admin"], role=UserRole.ADMIN, raw_claims={}
    )
    pdf_bytes = build_synthetic_regulatory_pdf_bytes()
    src = RegulatorySourceRecord(
        source_code="SYN-MKT-EXT-01",
        title="External Research Only",
        issuing_authority="Synthetic Analyst",
        version_label="v1",
        checksum_sha256=compute_sha256_hex(pdf_bytes),
        permitted_use=PermittedUseClass.EXTERNAL_RESEARCH_NON_RUNTIME,
        review_status=SourceReviewStatus.DRAFT,
        journey_code="SYNTHETIC-MSME-REG-2026",
        environment_classification=SourceEnvironmentClass.OFFICIAL_PROD,
        is_synthetic=False,
        organizer_journey_confirmed=False,
        created_by=uids["admin"],
    )
    parsed = asyncio.run(parse_pdf_document(pdf_bytes))
    chunks = chunk_regulatory_document(pages=parsed.pages, source=src)
    created = krepo.create_draft_source(src, chunks=chunks, principal=admin_principal)
    reviewed = SourceVaultManager.review_source(
        source=created, principal=admin_principal, approve=True
    )
    krepo.transition_source_status(
        created.source_id,
        expected_previous_status=SourceReviewStatus.DRAFT,
        updated_source=reviewed,
        principal=admin_principal,
    )
    from app.core.exceptions import EnvironmentIsolationError

    with pytest.raises(EnvironmentIsolationError):
        SourceVaultManager.activate_source(
            source=reviewed,
            principal=admin_principal,
            organizer_journey_confirmed=False,
        )

    res = tc.post(
        f"/api/v1/cases/{cid}/escalations/{esc_id}/resolve",
        headers=h["reviewer_a"],
        json={
            "expected_revision": rev,
            "outcome": "clarification_provided_re_evaluate",
            "reviewer_notes": "Attempted citation of external research source.",
            "cited_source_ids": [src.source_id],
        },
    )
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "unsupported_reviewer_resolution"


def test_dossier_handles_structured_source_citations_without_page_number(client) -> None:
    from app.modules.authority_bridge import (
        AuthorityBridgeEngine,
        EscalationSummary,
        EscalationTriggerReason,
    )
    from app.modules.readiness_pack import (
        ReadinessOutcome,
        StructuredDecisionPack,
        StructuredSourceCitation,
    )

    _tc, _h, uids, _settings = client
    manifest = build_synthetic_rule_manifest()
    esc = EscalationSummary(
        case_id="case-c1",
        trigger_reason=EscalationTriggerReason.AMBIGUOUS_REQUIREMENT,
        summary="Verify StructuredSourceCitation dossier tolerance.",
    )
    pack = StructuredDecisionPack(
        case_id="case-c1",
        case_revision=1,
        version_no=1,
        pack_type="escalation_dossier",
        readiness_outcome=ReadinessOutcome.HUMAN_CLARIFICATION_REQUIRED,
        recommended_next_action="Inspect citation",
        cited_sources=[
            StructuredSourceCitation(
                source_id=uids["admin"],
                source_code="SYN-01",
                source_version="1.0.0",
                clause_ref="Clause 5.1",
            )
        ],
    )
    dossier = AuthorityBridgeEngine.build_dossier(
        escalation=esc,
        case_code="SYN-CASE-01",
        business_name="Test MSME",
        journey_id="SYNTHETIC-MSME-REG-2026",
        ruleset_version=manifest.ruleset_version,
        case_revision=1,
        facts={},
        fact_schemas=manifest.fact_schemas,
        contradictions=[],
        document_extractions=[],
        ledger_items=[],
        packs=[pack],
        evidence_edges=[],
        missing_documents=[],
    )
    assert len(dossier.supporting_citations) == 1
    assert dossier.supporting_citations[0].source_code == "SYN-01"
    assert dossier.supporting_citations[0].page_number is None


def test_selected_escalation_pdf_is_private_current_and_read_only(client) -> None:
    import pymupdf

    tc, h, _, _ = client
    case = _create_case_with_ambiguous_escalation(tc, h)
    base = f"/api/v1/cases/{case['case_id']}"
    owner = h["applicant_a"]
    first = case["escalations"][0]["escalation_id"]
    question = "Please clarify the machinery requirement for this assessment."
    opened = tc.post(
        f"{base}/escalations/request",
        headers=owner,
        json={
            "expected_revision": case["case_revision"],
            "trigger_reason": "user_requested",
            "summary": question,
        },
    )
    assert opened.status_code in (200, 201), opened.text
    current = tc.get(base, headers=owner).json()
    rev = current["case_revision"]
    second = next(e["escalation_id"] for e in current["escalations"] if e["summary"] == question)

    def download(eid, headers, version=rev):
        return tc.get(
            f"{base}/escalations/{eid}/pdf?expected_revision={version}", headers=headers
        )

    assert download(second, h["applicant_b"]).status_code in (403, 404)
    assert download(second, h["reviewer_b"]).status_code in (403, 404)
    assert download(second, owner, rev - 1).status_code == 409
    assert download("unknown", owner).status_code == 404
    for eid in (first, second):
        response = download(eid, owner)
        assert response.status_code == 200
        assert response.headers["content-type"] == "application/pdf"
        assert "no-store" in response.headers["cache-control"]
        with pymupdf.open(stream=response.content, filetype="pdf") as pdf:
            pages = [page.get_text() for page in pdf]
            assert all("NOT FOR OFFICIAL SUBMISSION" in p for p in pages)
            text = " ".join(" ".join(pages).split())
            assert "Human review request" in text
            assert f"Case revision {rev}" in text
            assert (question in text) == (eid == second)
            assert "Mock Application Draft" not in text
    after = tc.get(base, headers=owner).json()
    assert after["case_revision"] == rev
    assert after["packs"] == current["packs"]


def test_health_responds_while_reviewer_queue_is_blocked(client, monkeypatch) -> None:
    from app.services import DeterministicCaseService

    tc, headers, _, _ = client
    entered = threading.Event()
    release = threading.Event()

    def slow_queue(*args, **kwargs):
        entered.set()
        release.wait(timeout=6)
        return []

    monkeypatch.setattr(DeterministicCaseService, "list_reviewer_queue", slow_queue)
    with ThreadPoolExecutor(max_workers=2) as executor:
        queue = executor.submit(tc.get, "/api/v1/reviewer/queue", headers=headers["admin"])
        try:
            assert entered.wait(timeout=3)
            health = executor.submit(tc.get, "/api/v1/health")
            assert health.result(timeout=2).status_code == 200
            assert not queue.done()
        finally:
            release.set()
        assert queue.result(timeout=3).status_code == 200
