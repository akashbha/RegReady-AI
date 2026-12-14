"""Shared adapter status schemas enforcing honest readiness reporting."""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class ProviderState(StrEnum):
    """Explicit readiness states; distinguish configured-unverified from live-reachable."""

    UNCONFIGURED = "unconfigured"
    CONFIGURED = "configured"
    CONFIGURED_UNVERIFIED = "configured_unverified"
    REACHABLE = "reachable"
    FAILING = "failing"
    DEGRADED = "degraded"


class ServiceStatusItem(BaseModel):
    """Health & readiness summary for an individual external service."""

    service_name: str
    provider: str
    status: ProviderState
    detail: str
    model: str | None = None
    last_checked_at: datetime | None = None
    last_latency_ms: int | None = None
    required_env_vars: list[str] = Field(default_factory=list)


class ServicesHealthSummary(BaseModel):
    """Aggregate readiness response across backend dependencies."""

    overall_mode: str
    synthetic_fixtures_enabled: bool
    organizer_journey_confirmed: bool
    services: list[ServiceStatusItem]
