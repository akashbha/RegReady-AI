"""Contracts for Minimum Question Engine: dependency-driven next question selection."""

from pydantic import BaseModel, Field


class NextQuestionPrompt(BaseModel):
    """Minimal unanswered fact request derived from rule dependencies."""

    fact_key: str
    prompt_text: str
    reason_requirement_codes: list[str] = Field(default_factory=list)
    is_decision_critical: bool = True
    language_code: str = "en-IN"
