"""Contracts for Evaluation Harness: strictly observed real benchmark records."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class EvaluationRunRecord(BaseModel):
    """Observed benchmark execution summary stored in evaluation_runs."""

    run_id: str
    run_label: str
    suite_name: str
    total_cases: int = Field(ge=0)
    passed_cases: int = Field(ge=0)
    failed_cases: int = Field(ge=0)
    metrics: dict[str, Any] = Field(default_factory=dict)
    started_at: datetime
    completed_at: datetime | None = None


class EvaluationDashboardResponse(BaseModel):
    """API response explicitly declaring empty state when no benchmark runs exist."""

    metrics_available: bool = False
    status_note: str = (
        "No evaluation runs have been executed yet (Evaluation Harness scheduled for Phase 7). "
        "Synthetic or fabricated metrics are strictly disabled."
    )
    runs: list[EvaluationRunRecord] = Field(default_factory=list)
