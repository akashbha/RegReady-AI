"""Regression coverage for negative answers in review requests."""

import pymupdf

from app.modules.authority_bridge import (
    AuthorityBridgeEngine,
    EscalationSummary,
    EscalationTriggerReason,
)
from app.modules.authority_bridge.pdf import render_escalation_pdf
from app.modules.business_context import (
    BusinessContextManager,
    ConfirmationStatus,
    FactUpdateInput,
    FactVerificationStatus,
)
from app.modules.synthetic_journey import build_synthetic_rule_manifest


def test_confirmed_negative_answers_survive_dossier_and_pdf() -> None:
    manifest = build_synthetic_rule_manifest()
    request = EscalationSummary(
        case_id="case-negative",
        trigger_reason=EscalationTriggerReason.USER_REQUESTED,
        summary="Please review the machinery requirements.",
    )
    values = {
        "annual_turnover_inr": "6500000.00",
        "employee_count": 18,
        "enterprise_sector": "manufacturing",
        "operations_start_date": "2022-03-15",
        "premises_ownership_type": "owned",
        "uses_automated_machinery": True,
        "uses_hazardous_solvents": False,
        "in_prohibited_heritage_zone": False,
    }
    facts = {}
    for key, value in values.items():
        facts[key], _, _ = BusinessContextManager.apply_fact_update(
            case_id=request.case_id,
            existing_facts=facts,
            schema=manifest.fact_schemas[key],
            update=FactUpdateInput(
                fact_key=key, value=value, source_evidence_ref="turn:review-test"
            ),
        )

    def build():
        return AuthorityBridgeEngine.build_dossier(
            escalation=request,
            case_code="SYN-TEST",
            business_name="Synthetic Foods",
            journey_id="SYNTHETIC-MSME-REG-2026",
            ruleset_version=manifest.ruleset_version,
            case_revision=10,
            facts=facts,
            fact_schemas=manifest.fact_schemas,
            contradictions=[],
            document_extractions=[],
            ledger_items=[],
            packs=[],
            evidence_edges=[],
            missing_documents=[],
        )

    dossier = build()
    confirmed = {item.fact_key: item for item in dossier.confirmed_facts}
    assert set(confirmed) == set(values)
    assert not set(values).intersection(dossier.unconfirmed_fact_keys)
    assert confirmed["uses_automated_machinery"].normalized_value is True
    for key in ("uses_hazardous_solvents", "in_prohibited_heritage_zone"):
        item = confirmed[key]
        assert item.normalized_value is False
        assert item.verification_status == FactVerificationStatus.USER_CONFIRMED
        assert item.source_evidence_ref == "turn:review-test"
        assert item.version_id == facts[key].versions[-1].version_id

    with pymupdf.open(stream=render_escalation_pdf(dossier, request, []), filetype="pdf") as pdf:
        text = " ".join(" ".join(page.get_text() for page in pdf).split())
        assert "uses hazardous solvents No" in text
        assert "in prohibited heritage zone No" in text
        assert "uses automated machinery Yes" in text

    # Old snapshots put confirmed No answers in the pending list. Correct only the
    # matching revision on read, and leave the original snapshot untouched.
    negatives = [key for key, value in values.items() if value is False]
    legacy = dossier.model_copy(
        update={
            "confirmed_facts": [item for k, item in confirmed.items() if k not in negatives],
            "unconfirmed_fact_keys": negatives + dossier.unconfirmed_fact_keys,
        }
    )
    assert legacy.for_review(request.case_id, 10, facts) == dossier
    assert len(legacy.confirmed_facts) == 6
    assert legacy.for_review(request.case_id, 11, facts) is legacy
    assert legacy.for_review("other-case", 10, facts) is legacy

    # A false value alone cannot establish confirmation.
    key = "uses_hazardous_solvents"
    version = facts[key].versions[-1]
    for status in (ConfirmationStatus.UNCONFIRMED, ConfirmationStatus.REJECTED):
        facts[key].versions[-1] = version.model_copy(update={"confirmation_status": status})
        assert key in build().unconfirmed_fact_keys
    facts[key].versions[-1] = version.model_copy(update={"normalized_value": None})
    assert key in build().unconfirmed_fact_keys
