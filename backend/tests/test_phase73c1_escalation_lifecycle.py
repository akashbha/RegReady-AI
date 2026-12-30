"""Phase 7.3C.1 Step 1 regression tests: structured escalation statuses & safe disclaimers."""

from __future__ import annotations

import pytest

from app.core.exceptions import DomainValidationError
from app.modules.authority_bridge import AuthorityBridgeEngine
from app.modules.evidence_graph import EvidenceGraphSnapshot
from app.modules.minimum_question import QuestionPlanResult
from app.modules.readiness_pack import ReadinessDecisionEngine


def _build_pack(
    *,
    escalation_reasons: list[str] | None = None,
    active_escalation_statuses: list[str] | None = None,
):
    return ReadinessDecisionEngine.build_decision_pack(
        case_id="case-syn-sahyadri",
        case_revision=14,
        version_no=1,
        facts={},
        ledger_items=[],
        question_plan=QuestionPlanResult(
            pending_questions=[],
            answered_fact_keys=[],
            irrelevant_fact_keys=[],
            stop_reason="all_questions_resolved",
        ),
        evidence_graph=EvidenceGraphSnapshot(
            case_id="case-syn-sahyadri",
            case_revision=14,
            nodes=[],
            edges=[],
            explanations=[],
        ),
        evaluated_pathway="SYN-STD",
        audit_references=[],
        is_synthetic=True,
        escalation_reasons=escalation_reasons,
        active_escalation_statuses=active_escalation_statuses,
    )


def test_no_escalations_no_waiting_action() -> None:
    pack = _build_pack(escalation_reasons=[], active_escalation_statuses=[])
    assert not any("reviewer" in a.lower() for a in pack.permissible_next_actions)


def test_open_escalation_shows_assignment_guidance() -> None:
    pack = _build_pack(
        escalation_reasons=["manual_review (open): Applicant requested review"],
        active_escalation_statuses=["open"],
    )
    assert any("assignment" in a.lower() for a in pack.permissible_next_actions)


def test_in_review_escalation_shows_active_review_guidance() -> None:
    pack = _build_pack(
        escalation_reasons=["manual_review (in_review): Reviewer inspecting"],
        active_escalation_statuses=["in_review"],
    )
    assert any("active human review" in a.lower() for a in pack.permissible_next_actions)


def test_returned_to_user_instructs_applicant_response() -> None:
    pack = _build_pack(
        escalation_reasons=["manual_review (returned_to_user): Need clarification"],
        active_escalation_statuses=["returned_to_user"],
    )
    assert any("respond to the reviewer" in a.lower() for a in pack.permissible_next_actions)


def test_resolved_escalation_removes_stale_waiting_but_preserves_history() -> None:
    reasons = ["manual_review (resolved): Clarification completed"]
    pack = _build_pack(
        escalation_reasons=reasons,
        active_escalation_statuses=[],
    )
    assert pack.escalation_reasons == reasons
    assert not any(
        "await" in a.lower() and "reviewer" in a.lower() for a in pack.permissible_next_actions
    )


def test_reopened_escalation_restores_pending_action() -> None:
    pack = _build_pack(
        escalation_reasons=[
            "manual_review (resolved): First resolution",
            "manual_review (open): Reopened for second review",
        ],
        active_escalation_statuses=["open"],
    )
    assert any("assignment" in a.lower() for a in pack.permissible_next_actions)


def test_multiple_resolved_escalations_no_waiting_action() -> None:
    pack = _build_pack(
        escalation_reasons=[
            "manual_review (resolved): First review completed",
            "manual_review (resolved): Second review completed",
        ],
        active_escalation_statuses=[],
    )
    assert len(pack.escalation_reasons) == 2
    assert not any(
        "await" in a.lower() and "reviewer" in a.lower() for a in pack.permissible_next_actions
    )


def test_multiple_and_mixed_escalations_deduplicated() -> None:
    pack = _build_pack(
        escalation_reasons=[
            "manual_review (resolved): Old item",
            "manual_review (open): New item 1",
            "manual_review (open): New item 2",
            "manual_review (returned_to_user): Need response",
        ],
        active_escalation_statuses=["open", "open", "returned_to_user"],
    )
    assert len(pack.permissible_next_actions) == len(set(pack.permissible_next_actions))
    assert any("assignment" in a.lower() for a in pack.permissible_next_actions)
    assert any("respond to the reviewer" in a.lower() for a in pack.permissible_next_actions)


def test_exact_safe_negative_synthetic_disclaimer_accepted() -> None:
    text = (
        "This resolution is limited to the synthetic prototype and does not constitute "
        "official government approval, certification or regulatory clearance."
    )
    AuthorityBridgeEngine.assert_safe_reviewer_text(text)


@pytest.mark.parametrize(
    "bad_text",
    [
        "This case has received government approval.",
        "This does not constitute government approval, and actually grants official approval.",
        "Please override deterministic rule for this bakery.",
        "We can waive mandatory requirement for this synthetic case.",
    ],
)
def test_affirmative_and_mixed_prohibited_claims_rejected(bad_text: str) -> None:
    with pytest.raises(DomainValidationError):
        AuthorityBridgeEngine.assert_safe_reviewer_text(bad_text)
