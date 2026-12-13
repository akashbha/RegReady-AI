"""Replaceable speech provider adapter for Sarvam STT and TTS."""

from typing import Protocol

from pydantic import BaseModel

from app.adapters.base import ProviderState, ServiceStatusItem
from app.core.config import Settings
from app.core.exceptions import ProviderUnconfiguredError


class TranscriptionResult(BaseModel):
    """Normalized STT output contract."""

    transcript: str
    language_code: str
    provider: str
    latency_ms: int


class SynthesisResult(BaseModel):
    """Normalized TTS output contract."""

    audio_bytes: bytes
    mime_type: str
    language_code: str
    provider: str


class SpeechProvider(Protocol):
    """Interface for replaceable STT/TTS providers."""

    def get_status(self) -> ServiceStatusItem:
        """Report honest configuration readiness."""
        ...

    async def transcribe(self, audio_bytes: bytes, language_code: str) -> TranscriptionResult:
        """Transcribe speech to text."""
        ...

    async def synthesize(self, text: str, language_code: str) -> SynthesisResult:
        """Synthesize text to speech."""
        ...


class SarvamSpeechAdapter:
    """Sarvam AI STT/TTS adapter (live HTTP transport implemented in Phase 3)."""

    def __init__(self, settings: Settings):
        self._settings = settings

    def get_status(self) -> ServiceStatusItem:
        if self._settings.is_sarvam_configured:
            return ServiceStatusItem(
                service_name="speech",
                provider="sarvam",
                status=ProviderState.CONFIGURED,
                detail="SARVAM_API_KEY present; Phase 3 HTTP client integration pending.",
                required_env_vars=["SARVAM_API_KEY"],
            )
        return ServiceStatusItem(
            service_name="speech",
            provider="sarvam",
            status=ProviderState.UNCONFIGURED,
            detail="SARVAM_API_KEY is not set; voice transcription/synthesis disabled.",
            required_env_vars=["SARVAM_API_KEY"],
        )

    async def transcribe(self, audio_bytes: bytes, language_code: str) -> TranscriptionResult:
        if not self._settings.is_sarvam_configured:
            raise ProviderUnconfiguredError("sarvam-stt", "SARVAM_API_KEY")
        raise NotImplementedError("Live Sarvam STT invocation is scheduled for Phase 3.")

    async def synthesize(self, text: str, language_code: str) -> SynthesisResult:
        if not self._settings.is_sarvam_configured:
            raise ProviderUnconfiguredError("sarvam-tts", "SARVAM_API_KEY")
        raise NotImplementedError("Live Sarvam TTS invocation is scheduled for Phase 3.")
