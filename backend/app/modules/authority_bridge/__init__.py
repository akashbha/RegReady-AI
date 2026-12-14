"""Contracts for AuthorityBridge: clarification, bounded refusal, and human escalation."""

import uuid
from enum import StrEnum

from pydantic import BaseModel, Field


class EscalationTriggerReason(StrEnum):
    """Deterministic causes for routing a case to a human reviewer."""

    AMBIGUOUS_REQUIREMENT = "ambiguous_requirement"
    CONFLICTING_EVIDENCE = "conflicting_evidence"
    UNMET_CONDITION = "unmet_condition"
    PROMPT_INJECTION_OR_POLICY = "prompt_injection_or_policy"
    USER_REQUESTED = "user_requested"


class EscalationSummary(BaseModel):
    """Structured handoff packet for Reviewer Workspace."""

    escalation_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    case_id: str
    trigger_reason: EscalationTriggerReason
    summary: str
    unresolved_items: list[str] = Field(default_factory=list)
    status: str = "open"
    assigned_reviewer_id: str | None = None
