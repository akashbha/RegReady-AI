"""Shared adapter status schemas enforcing honest readiness reporting."""

from enum import StrEnum

from pydantic import BaseModel, Field


class ProviderState(StrEnum):
    """Explicit readiness states; never claim configured without real config."""

    CONFIGURED = "configured"
    UNCONFIGURED = "unconfigured"
    DEGRADED = "degraded"


class ServiceStatusItem(BaseModel):
    """Health & readiness summary for an individual external service."""

    service_name: str
    provider: str
    status: ProviderState
    detail: str
    required_env_vars: list[str] = Field(default_factory=list)


class ServicesHealthSummary(BaseModel):
    """Aggregate readiness response across backend dependencies."""

    overall_mode: str
    synthetic_fixtures_enabled: bool
    organizer_journey_confirmed: bool
    services: list[ServiceStatusItem]
