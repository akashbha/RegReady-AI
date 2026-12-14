"""Tests for Ledger consistency, Minimum Question Engine, EvidenceGraph, Readiness, and JWKS."""

import secrets
from unittest.mock import MagicMock, patch

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from app.core.config import Settings
from app.core.exceptions import DomainValidationError
from app.core.security import UserRole, decode_supabase_jwt
from app.modules.business_context import (
    BusinessContextManager,
    BusinessFactRecord,
    FactUpdateInput,
    FactVerificationStatus,
)
from app.modules.evidence_graph import EvidenceGraphBuilder
from app.modules.minimum_question import MinimumQuestionEngine
from app.modules.path_delta import EvidenceSubmissionRecord, PathDeltaEngine
from app.modules.readiness_pack import (
    ReadinessDecisionEngine,
    ReadinessOutcome,
    assert_no_prohibited_claims,
)
from app.modules.regulatory_ledger import (
    LedgerRequirementState,
    RequirementApplicability,
    RequirementFulfilment,
    validate_state_combination,
)
from app.modules.synthetic_journey import build_synthetic_rule_manifest


def _confirm(facts: dict[str, BusinessFactRecord], key: str, value: object) -> None:
    manifest = build_synthetic_rule_manifest()
    rec, _, _ = BusinessContextManager.apply_fact_update(
        case_id="c-unit",
        existing_facts=facts,
        schema=manifest.fact_schemas[key],
        update=FactUpdateInput(
            fact_key=key,
            value=value,
            source_evidence_ref="turn:test",
            verification_status=FactVerificationStatus.USER_CONFIRMED,
        ),
    )
    facts[key] = rec


def test_ledger_rejects_inconsistent_applicability_and_fulfilment_pairs() -> None:
    invalid_pairs = [
        (RequirementApplicability.INAPPLICABLE, RequirementFulfilment.SATISFIED),
        (RequirementApplicability.INAPPLICABLE, RequirementFulfilment.MISSING),
        (RequirementApplicability.APPLICABLE, RequirementFulfilment.NOT_REQUIRED),
        (RequirementApplicability.UNRESOLVED, RequirementFulfilment.SATISFIED),
        (RequirementApplicability.CONDITIONAL, RequirementFulfilment.SATISFIED),
    ]
    for app_state, ful_state in invalid_pairs:
        with pytest.raises(DomainValidationError, match="Invalid ledger state combination"):
            validate_state_combination(app_state, ful_state)

    with pytest.raises(DomainValidationError, match="Invalid ledger state combination"):
        LedgerRequirementState(
            requirement_code="REQ-BAD",
            title="Invalid state combo",
            applicability=RequirementApplicability.INAPPLICABLE,
            fulfilment_status=RequirementFulfilment.SATISFIED,
        )


def test_minimum_question_excludes_inapplicable_and_detects_ambiguity() -> None:
    manifest = build_synthetic_rule_manifest()
    facts: dict[str, BusinessFactRecord] = {}
    _confirm(facts, "enterprise_sector", "trading")
    _confirm(facts, "in_prohibited_heritage_zone", False)
    _confirm(facts, "premises_ownership_type", "owned")

    snap = PathDeltaEngine.evaluate(
        case_id="c-mq",
        case_revision=1,
        manifest=manifest,
        facts=facts,
        evidence_items=[],
    )
    plan = MinimumQuestionEngine.plan_questions(
        manifest=manifest,
        facts=facts,
        rule_results=snap.rule_results,
        ledger_items=snap.ledger_items,
    )
    pending_keys = {q.fact_key for q in plan.pending_questions}
    assert "annual_turnover_inr" in pending_keys
    assert "employee_count" in pending_keys
    # Manufacturing-only and hybrid-only facts must be excluded for a trading enterprise
    assert "uses_hazardous_solvents" not in pending_keys
    assert "uses_automated_machinery" not in pending_keys
    assert "uses_hazardous_solvents" in plan.excluded_inapplicable_facts
    assert plan.escalation_required is False

    # Hybrid artisanal digital unit with all facts confirmed -> triggers ambiguity escalation
    hybrid_facts: dict[str, BusinessFactRecord] = {}
    _confirm(hybrid_facts, "enterprise_sector", "hybrid_artisanal_digital")
    _confirm(hybrid_facts, "annual_turnover_inr", "3000000.00")
    _confirm(hybrid_facts, "employee_count", 6)
    _confirm(hybrid_facts, "premises_ownership_type", "home_based")
    _confirm(hybrid_facts, "in_prohibited_heritage_zone", False)
    _confirm(hybrid_facts, "uses_automated_machinery", True)

    hybrid_snap = PathDeltaEngine.evaluate(
        case_id="c-ambig",
        case_revision=1,
        manifest=manifest,
        facts=hybrid_facts,
        evidence_items=[],
    )
    hybrid_plan = MinimumQuestionEngine.plan_questions(
        manifest=manifest,
        facts=hybrid_facts,
        rule_results=hybrid_snap.rule_results,
        ledger_items=hybrid_snap.ledger_items,
    )
    assert hybrid_plan.escalation_required is True
    assert hybrid_plan.next_question is not None
    assert hybrid_plan.next_question.requires_human_escalation is True


def test_transitive_dependency_recomputation_and_missing_provenance() -> None:
    manifest = build_synthetic_rule_manifest()
    facts: dict[str, BusinessFactRecord] = {}
    _confirm(facts, "enterprise_sector", "service")
    _confirm(facts, "annual_turnover_inr", "4000000.00")
    _confirm(facts, "employee_count", 8)
    _confirm(facts, "premises_ownership_type", "leased_industrial")
    _confirm(facts, "in_prohibited_heritage_zone", False)

    snap1 = PathDeltaEngine.evaluate(
        case_id="c-trans",
        case_revision=1,
        manifest=manifest,
        facts=facts,
        evidence_items=[],
    )
    assert snap1.evaluated_pathway == "PATHWAY_MICRO_EXEMPT_FILING"
    ledger1 = {i.requirement_code: i for i in snap1.ledger_items}
    # RULE-SYN-LEASED-PREMISES depends on RULE-SYN-PATH-STANDARD -> inapplicable in Micro
    assert (
        ledger1["REQ-SYN-LEASE-INSPECTION"].applicability == RequirementApplicability.INAPPLICABLE
    )

    # employee_count=14 activates RULE-SYN-PATH-STANDARD and RULE-SYN-LEASED-PREMISES
    _confirm(facts, "employee_count", 14)
    snap2 = PathDeltaEngine.evaluate(
        case_id="c-trans",
        case_revision=2,
        manifest=manifest,
        facts=facts,
        evidence_items=[],
        previous_snapshot=snap1,
        trigger_reason="fact_changed:employee_count",
        trigger_fact_key="employee_count",
        active_pack_ids_to_invalidate=["pack-1"],
    )
    assert snap2.evaluated_pathway == "PATHWAY_STANDARD_REGISTRATION"
    assert snap2.delta is not None
    assert "RULE-SYN-LEASED-PREMISES" in snap2.delta.affected_rule_ids
    assert "RULE-SYN-SOLVENT-SAFETY" in snap2.delta.preserved_rule_ids
    assert snap2.delta.invalidated_pack_ids == ["pack-1"]

    ledger2 = {i.requirement_code: i for i in snap2.ledger_items}
    assert ledger2["REQ-SYN-LEASE-INSPECTION"].applicability == RequirementApplicability.APPLICABLE
    assert ledger2["REQ-SYN-LEASE-INSPECTION"].fulfilment_status == RequirementFulfilment.MISSING

    # Missing evidence prevents EvidenceGraph & Readiness from claiming fully supported / ready
    graph = EvidenceGraphBuilder.build_snapshot(
        case_id="c-trans",
        case_revision=2,
        execution_id=snap2.execution_id,
        facts=facts,
        rule_results=snap2.rule_results,
        ledger_items=snap2.ledger_items,
    )
    exp_map = {e.requirement_code: e for e in graph.explanations}
    assert exp_map["REQ-SYN-LEASE-INSPECTION"].is_fully_supported is False
    assert "synthetic_lease_noc" in exp_map["REQ-SYN-LEASE-INSPECTION"].missing_evidence_types

    plan2 = MinimumQuestionEngine.plan_questions(
        manifest=manifest,
        facts=facts,
        rule_results=snap2.rule_results,
        ledger_items=snap2.ledger_items,
    )
    pack = ReadinessDecisionEngine.build_decision_pack(
        case_id="c-trans",
        case_revision=2,
        version_no=1,
        facts=facts,
        ledger_items=snap2.ledger_items,
        question_plan=plan2,
        evidence_graph=graph,
        evaluated_pathway=snap2.evaluated_pathway,
        audit_references=["aud-1"],
    )
    assert pack.readiness_outcome == ReadinessOutcome.MISSING_DOCUMENTS
    assert "REQ-SYN-LEASE-INSPECTION:synthetic_lease_noc" in pack.missing_evidence

    # Supplying all verified evidence transitions to READY_FOR_MOCK_PREPARATION
    evidence_all = [
        EvidenceSubmissionRecord(
            case_id="c-trans",
            evidence_type="synthetic_identity_declaration",
            title="ID",
            status="verified",
        ),
        EvidenceSubmissionRecord(
            case_id="c-trans",
            evidence_type="synthetic_turnover_ledger",
            title="Turnover",
            status="verified",
        ),
        EvidenceSubmissionRecord(
            case_id="c-trans",
            evidence_type="synthetic_lease_noc",
            title="Lease NOC",
            status="verified",
        ),
    ]
    snap3 = PathDeltaEngine.evaluate(
        case_id="c-trans",
        case_revision=3,
        manifest=manifest,
        facts=facts,
        evidence_items=evidence_all,
    )
    graph3 = EvidenceGraphBuilder.build_snapshot(
        case_id="c-trans",
        case_revision=3,
        execution_id=snap3.execution_id,
        facts=facts,
        rule_results=snap3.rule_results,
        ledger_items=snap3.ledger_items,
    )
    plan3 = MinimumQuestionEngine.plan_questions(
        manifest=manifest,
        facts=facts,
        rule_results=snap3.rule_results,
        ledger_items=snap3.ledger_items,
    )
    pack3 = ReadinessDecisionEngine.build_decision_pack(
        case_id="c-trans",
        case_revision=3,
        version_no=2,
        facts=facts,
        ledger_items=snap3.ledger_items,
        question_plan=plan3,
        evidence_graph=graph3,
        evaluated_pathway=snap3.evaluated_pathway,
        audit_references=["aud-2"],
    )
    assert pack3.readiness_outcome == ReadinessOutcome.READY_FOR_MOCK_PREPARATION


def test_authority_claim_guard_rejects_prohibited_phrasing() -> None:
    for bad in [
        "This unit is officially approved.",
        "Business is certified compliant under MSME rules.",
        "Guaranteed eligible for filing.",
    ]:
        with pytest.raises(DomainValidationError, match="Prohibited official approval"):
            assert_no_prohibited_claims(bad)


def test_jwks_asymmetric_jwt_and_ignores_user_metadata_role() -> None:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()

    # Attempt privilege escalation via user_metadata.role="admin" while app_metadata has no admin
    token = jwt.encode(
        {
            "sub": "user-jwks-1",
            "iss": "https://example.supabase.co/auth/v1",
            "aud": "authenticated",
            "role": "authenticated",
            "user_metadata": {"role": "admin"},
            "app_metadata": {"role": "msme_applicant"},
        },
        private_key,
        algorithm="RS256",
        headers={"kid": "test-kid-1"},
    )

    settings = Settings(
        _env_file=None,
        app_env="test",
        supabase_url="https://example.supabase.co",
        supabase_publishable_key=secrets.token_urlsafe(16),
    )

    fake_signing_key = MagicMock()
    fake_signing_key.key = public_key
    fake_jwk_client = MagicMock()
    fake_jwk_client.get_signing_key_from_jwt.return_value = fake_signing_key

    with patch("app.core.security._get_jwk_client", return_value=fake_jwk_client):
        principal = decode_supabase_jwt(token, settings)

    assert principal.user_id == "user-jwks-1"
    assert principal.role == UserRole.MSME_APPLICANT
