"""Contracts for PathDelta Engine: dependency evaluation and draft invalidation."""

from pydantic import BaseModel, Field


class RequirementDiffItem(BaseModel):
    """Single requirement status change between two deterministic rule executions."""

    requirement_code: str
    change_type: str = Field(pattern="^(added|removed|applicability_changed|fulfilment_changed)$")
    previous_state: str | None = None
    new_state: str | None = None


class PathDeltaSummary(BaseModel):
    """Result of recomputing regulatory pathway after a business fact changes."""

    trigger_fact_key: str
    changes: list[RequirementDiffItem] = Field(default_factory=list)
    invalidated_pack_ids: list[str] = Field(default_factory=list)
