"""Contracts for Regulatory State Ledger: separating applicability from fulfilment."""

from enum import StrEnum

from pydantic import BaseModel, Field


class RequirementApplicability(StrEnum):
    """Whether a requirement applies to the business under confirmed facts."""

    APPLICABLE = "applicable"
    CONDITIONAL = "conditional"
    INAPPLICABLE = "inapplicable"
    UNRESOLVED = "unresolved"


class RequirementFulfilment(StrEnum):
    """Whether supporting evidence satisfies an applicable requirement."""

    NOT_STARTED = "not_started"
    MISSING_EVIDENCE = "missing_evidence"
    CONFLICTING_EVIDENCE = "conflicting_evidence"
    SATISFIED = "satisfied"
    UNRESOLVED_CONDITION = "unresolved_condition"
    ESCALATED = "escalated"


class LedgerRequirementState(BaseModel):
    """Combined deterministic ledger entry for one regulatory requirement."""

    requirement_code: str
    title: str
    applicability: RequirementApplicability
    fulfilment_status: RequirementFulfilment
    depends_on_facts: list[str] = Field(default_factory=list)
    citation_clause_refs: list[str] = Field(default_factory=list)
    rationale: str = ""
