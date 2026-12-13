"""Contracts for Business Context Manager: versioned facts and contradictions."""

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class FactVerificationStatus(StrEnum):
    """Verification lifecycle separating LLM candidates from confirmed facts."""

    EXTRACTED_CANDIDATE = "extracted_candidate"
    USER_CONFIRMED = "user_confirmed"
    DOCUMENT_SUPPORTED = "document_supported"
    CONFLICTING = "conflicting"
    SUPERSEDED = "superseded"
    REJECTED = "rejected"


class BusinessFactVersion(BaseModel):
    """Immutable version record for a single business fact."""

    version_no: int = Field(ge=1)
    fact_key: str = Field(pattern="^[a-z0-9_]+$")
    value: Any
    value_type: str
    source_type: str
    verification_status: FactVerificationStatus
    is_decision_critical: bool = False
    confirmed_at: datetime | None = None
    change_reason: str | None = None
