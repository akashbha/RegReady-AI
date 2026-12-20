"""Contracts for Evaluation Harness: strictly observed real benchmark records."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class EvaluationCaseOutcome(BaseModel):
    """Sanitized single benchmark case result persisted in evaluation_case_results."""

    case_result_id: str | None = None
    scenario_code: str
    scenario_category: str
    passed: bool
    status: str = Field(
        default="passed",
        pattern="^(passed|failed|skipped|pending|provider_error)$",
    )
    latency_ms: int | None = Field(default=None, ge=0)
    token_usage: dict[str, Any] = Field(default_factory=dict)
    estimated_cost_usd: float | None = None
    actual_output: dict[str, Any] = Field(default_factory=dict)
    failure_reason: str | None = None


class EvaluationRunRecord(BaseModel):
    """Observed benchmark execution summary stored in evaluation_runs."""

    run_id: str
    run_label: str
    suite_name: str
    execution_mode: str = "offline_deterministic"
    dataset_version: str | None = None
    dataset_sha256: str | None = None
    git_commit_sha: str | None = None
    provider_config: dict[str, Any] = Field(default_factory=dict)
    total_cases: int = Field(ge=0)
    passed_cases: int = Field(ge=0)
    failed_cases: int = Field(ge=0)
    skipped_cases: int = Field(default=0, ge=0)
    pending_cases: int = Field(default=0, ge=0)
    provider_error_cases: int = Field(default=0, ge=0)
    metrics: dict[str, Any] = Field(default_factory=dict)
    case_results: list[EvaluationCaseOutcome] = Field(default_factory=list)
    started_at: datetime
    completed_at: datetime | None = None
    triggered_by: str | None = None


class EvaluationDashboardResponse(BaseModel):
    """API response explicitly declaring real persisted state or honest pending gates."""

    metrics_available: bool = False
    environment: str = "SYNTHETIC-MSME-REG-2026"
    organizer_journey_confirmed: bool = False
    human_voice_recordings_count: int = 0
    human_voice_evaluation_status: str = "pending_consenting_speakers"
    status_note: str = (
        "No evaluation runs have been executed yet. "
        "Synthetic or fabricated metrics are strictly disabled."
    )
    runs: list[EvaluationRunRecord] = Field(default_factory=list)
