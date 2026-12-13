"""Regulatory State Ledger: independent Applicability vs. Fulfilment classification."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field

from app.core.exceptions import DomainValidationError


class RequirementApplicability(StrEnum):
    """Whether a requirement applies to the business under confirmed facts."""

    APPLICABLE = "applicable"
    CONDITIONAL = "conditional"
    INAPPLICABLE = "inapplicable"
    UNRESOLVED = "unresolved"


class RequirementFulfilment(StrEnum):
    """Whether evidence and prescribed conditions fulfil an applicable requirement."""

    SATISFIED = "satisfied"
    MISSING = "missing"
    UNMET = "unmet"
    CONFLICTING = "conflicting"
    NOT_ASSESSED = "not_assessed"
    NOT_REQUIRED = "not_required"
    # Phase 1 backward-compatibility enum aliases mapping to the 6 canonical states
    MISSING_EVIDENCE = "missing"
    CONFLICTING_EVIDENCE = "conflicting"
    NOT_STARTED = "not_assessed"
    UNRESOLVED_CONDITION = "not_assessed"


VALID_STATE_COMBINATIONS: dict[RequirementApplicability, frozenset[RequirementFulfilment]] = {
    RequirementApplicability.APPLICABLE: frozenset(
        {
            RequirementFulfilment.SATISFIED,
            RequirementFulfilment.MISSING,
            RequirementFulfilment.UNMET,
            RequirementFulfilment.CONFLICTING,
            RequirementFulfilment.NOT_ASSESSED,
        }
    ),
    RequirementApplicability.CONDITIONAL: frozenset(
        {
            RequirementFulfilment.NOT_ASSESSED,
            RequirementFulfilment.MISSING,
            RequirementFulfilment.CONFLICTING,
        }
    ),
    RequirementApplicability.INAPPLICABLE: frozenset({RequirementFulfilment.NOT_REQUIRED}),
    RequirementApplicability.UNRESOLVED: frozenset(
        {
            RequirementFulfilment.NOT_ASSESSED,
            RequirementFulfilment.CONFLICTING,
        }
    ),
}


def validate_state_combination(
    applicability: RequirementApplicability,
    fulfilment: RequirementFulfilment,
) -> None:
    """Reject inconsistent applicability + fulfilment combinations."""
    allowed = VALID_STATE_COMBINATIONS.get(applicability, frozenset())
    if fulfilment not in allowed:
        raise DomainValidationError(
            f"Invalid ledger state combination: applicability='{applicability.value}' "
            f"cannot pair with fulfilment='{fulfilment.value}'.",
            code="invalid_ledger_state",
        )


class EvidenceReferenceItem(BaseModel):
    """Typed supporting evidence record linked to a requirement."""

    evidence_id: str
    evidence_type: str
    title: str
    status: str = Field(default="verified", pattern="^(verified|missing|conflicting|rejected)$")
    sha256_hash: str | None = None


class LedgerRequirementState(BaseModel):
    """Deterministic requirement-level state with independent applicability and fulfilment."""

    requirement_code: str
    rule_id: str = ""
    rule_version: str = ""
    title: str
    mandatory: bool = True
    applicability: RequirementApplicability
    fulfilment_status: RequirementFulfilment
    depends_on_facts: list[str] = Field(default_factory=list)
    required_evidence_types: list[str] = Field(default_factory=list)
    evidence_references: list[str] = Field(default_factory=list)
    missing_evidence_types: list[str] = Field(default_factory=list)
    citation_clause_refs: list[str] = Field(default_factory=list)
    source_reference: str = ""
    clause_reference: str = ""
    case_revision: int = 0
    is_ambiguous: bool = False
    rationale: str = ""

    def model_post_init(self, __context: object) -> None:
        validate_state_combination(self.applicability, self.fulfilment_status)
