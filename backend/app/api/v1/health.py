"""Health, service-readiness, and governance manifest endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.adapters.base import ServicesHealthSummary
from app.adapters.llm_adapter import ConfigurableLLMAdapter
from app.adapters.speech_adapter import SarvamSpeechAdapter
from app.adapters.supabase_adapter import SupabaseServiceAdapter
from app.core.config import Settings, get_settings

router = APIRouter(tags=["health"])


class BasicHealthResponse(BaseModel):
    """Minimal liveness payload."""

    status: str
    app_name: str
    app_version: str
    app_env: str
    synthetic_fixtures_enabled: bool
    organizer_journey_confirmed: bool


@router.get("/health", response_model=BasicHealthResponse)
async def health_check(
    settings: Annotated[Settings, Depends(get_settings)],
) -> BasicHealthResponse:
    """Return liveness status and synthetic-fixture governance flags."""
    return BasicHealthResponse(
        status="ok",
        app_name=settings.app_name,
        app_version=settings.app_version,
        app_env=settings.app_env,
        synthetic_fixtures_enabled=settings.synthetic_fixtures_enabled,
        organizer_journey_confirmed=settings.organizer_journey_confirmed,
    )


@router.get("/health/services", response_model=ServicesHealthSummary)
async def services_health(
    settings: Annotated[Settings, Depends(get_settings)],
) -> ServicesHealthSummary:
    """Report genuine configuration status for Supabase, Sarvam Speech, and LLM providers."""
    supabase_adapter = SupabaseServiceAdapter(settings)
    speech_adapter = SarvamSpeechAdapter(settings)
    llm_adapter = ConfigurableLLMAdapter(settings)

    return ServicesHealthSummary(
        overall_mode="synthetic_prototype"
        if not settings.organizer_journey_confirmed
        else "official_journey_configured",
        synthetic_fixtures_enabled=settings.synthetic_fixtures_enabled,
        organizer_journey_confirmed=settings.organizer_journey_confirmed,
        services=[
            supabase_adapter.get_database_status(),
            supabase_adapter.get_auth_status(),
            speech_adapter.get_status(),
            llm_adapter.get_status(),
        ],
    )
