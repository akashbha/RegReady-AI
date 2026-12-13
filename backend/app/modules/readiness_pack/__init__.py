"""Contracts for Readiness Pack generation and anti-certification safeguards."""

import re
from enum import StrEnum

from pydantic import BaseModel, Field

SYNTHETIC_WATERMARK_TEXT = "SYNTHETIC PROTOTYPE - NOT FOR OFFICIAL SUBMISSION"

PROHIBITED_CERTIFICATION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bofficially\s+approved\b", re.IGNORECASE),
    re.compile(r"\bcompliance\s+certified\b", re.IGNORECASE),
    re.compile(r"\bgovernment\s+certified\b", re.IGNORECASE),
    re.compile(r"\blegally\s+certified\s+eligible\b", re.IGNORECASE),
)


class PackType(StrEnum):
    """Supported deterministic output pack types."""

    READINESS_REPORT = "readiness_report"
    MOCK_APPLICATION = "mock_application"
    ESCALATION_DOSSIER = "escalation_dossier"


def contains_prohibited_certification_claim(text: str) -> bool:
    """Return True if output text falsely implies official approval or certification."""
    return any(pattern.search(text) for pattern in PROHIBITED_CERTIFICATION_PATTERNS)


class ReadinessPackMetadata(BaseModel):
    """Server-enforced watermark and disclaimer metadata for generated packs."""

    pack_type: PackType
    version_no: int = Field(ge=1)
    is_synthetic: bool = True
    watermark_text: str = Field(default=SYNTHETIC_WATERMARK_TEXT, min_length=10)
    disclaimer: str = (
        "Readiness guidance prototype only. Does not submit to any government portal "
        "and does not constitute official approval or compliance certification."
    )
