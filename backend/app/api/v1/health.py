"""Health, service-readiness, and live provider-status endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.adapters.base import ServicesHealthSummary, ServiceStatusItem
from app.adapters.llm_adapter import ConfigurableLLMAdapter
from app.adapters.providers import get_llm_adapter, get_speech_adapter
from app.adapters.speech_adapter import SarvamSpeechAdapter
from app.adapters.supabase_adapter import SupabaseServiceAdapter
from app.core.config import Settings, get_settings
from app.core.security import AuthPrincipal, get_current_principal
from app.modules.vaani_engine.audio import ffmpeg_available

router = APIRouter(tags=["health"])


class BasicHealthResponse(BaseModel):
    """Minimal liveness payload."""

    status: str
    app_name: str
    app_version: str
    app_env: str
    synthetic_fixtures_enabled: bool
    organizer_journey_confirmed: bool


class ProviderStatusReport(BaseModel):
    """Provider readiness report (unconfigured, configured_unverified, reachable, failing)."""

    speech: ServiceStatusItem
    llm: ServiceStatusItem
    supabase_platform: ServiceStatusItem
    supabase_auth_jwt: ServiceStatusItem
    voice_streaming_enabled: bool
    ffmpeg_installed: bool
    max_audio_bytes: int
    max_audio_duration_seconds: float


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
    speech_adapter: Annotated[SarvamSpeechAdapter, Depends(get_speech_adapter)],
    llm_adapter: Annotated[ConfigurableLLMAdapter, Depends(get_llm_adapter)],
) -> ServicesHealthSummary:
    """Report genuine configuration status for Supabase, Sarvam Speech, and LLM providers."""
    supabase_adapter = SupabaseServiceAdapter(settings)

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


@router.get("/health/providers", response_model=ProviderStatusReport)
async def providers_status(
    settings: Annotated[Settings, Depends(get_settings)],
    speech_adapter: Annotated[SarvamSpeechAdapter, Depends(get_speech_adapter)],
    llm_adapter: Annotated[ConfigurableLLMAdapter, Depends(get_llm_adapter)],
) -> ProviderStatusReport:
    """Detailed Phase 3 readiness report distinguishing configured-unverified vs live-reachable."""
    supabase_adapter = SupabaseServiceAdapter(settings)
    return ProviderStatusReport(
        speech=speech_adapter.get_detailed_provider_status(),
        llm=llm_adapter.get_detailed_provider_status(),
        supabase_platform=supabase_adapter.get_database_status(),
        supabase_auth_jwt=supabase_adapter.get_auth_status(),
        voice_streaming_enabled=settings.enable_voice_streaming,
        ffmpeg_installed=ffmpeg_available(),
        max_audio_bytes=settings.max_audio_bytes,
        max_audio_duration_seconds=settings.max_audio_duration_seconds,
    )


@router.post("/health/providers/probe", response_model=ProviderStatusReport)
async def probe_live_providers(
    principal: Annotated[AuthPrincipal, Depends(get_current_principal)],
    settings: Annotated[Settings, Depends(get_settings)],
    speech_adapter: Annotated[SarvamSpeechAdapter, Depends(get_speech_adapter)],
    llm_adapter: Annotated[ConfigurableLLMAdapter, Depends(get_llm_adapter)],
) -> ProviderStatusReport:
    """Authenticated opt-in live probe for configured Sarvam and Gemini providers."""
    _ = principal
    await speech_adapter.probe_health()
    await llm_adapter.probe_health()
    supabase_adapter = SupabaseServiceAdapter(settings)
    return ProviderStatusReport(
        speech=speech_adapter.get_detailed_provider_status(),
        llm=llm_adapter.get_detailed_provider_status(),
        supabase_platform=supabase_adapter.get_database_status(),
        supabase_auth_jwt=supabase_adapter.get_auth_status(),
        voice_streaming_enabled=settings.enable_voice_streaming,
        ffmpeg_installed=ffmpeg_available(),
        max_audio_bytes=settings.max_audio_bytes,
        max_audio_duration_seconds=settings.max_audio_duration_seconds,
    )
