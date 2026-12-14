"""Contracts for VaaniEngine: multilingual voice intake, speech evidence, and confirmation."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from pydantic import BaseModel, Field


class LanguageOption(BaseModel):
    """Supported Indian language option for voice and UI navigation."""

    code: str
    display_name: str
    native_name: str
    sarvam_supported: bool = True


SUPPORTED_LANGUAGES: tuple[LanguageOption, ...] = (
    LanguageOption(code="en-IN", display_name="English (India)", native_name="English"),
    LanguageOption(code="hi-IN", display_name="Hindi", native_name="हिन्दी"),
    LanguageOption(code="kn-IN", display_name="Kannada", native_name="ಕನ್ನಡ"),
    LanguageOption(code="ta-IN", display_name="Tamil", native_name="தமிழ்"),
    LanguageOption(code="te-IN", display_name="Telugu", native_name="తెలుగు"),
    LanguageOption(code="bn-IN", display_name="Bengali", native_name="বাংলা"),
    LanguageOption(code="mr-IN", display_name="Marathi", native_name="मराठी"),
    LanguageOption(code="gu-IN", display_name="Gujarati", native_name="ગુજરાતી"),
)


class VoiceTurnDraft(BaseModel):
    """Contract for an incoming speech or text fallback turn prior to confirmation."""

    case_id: str
    channel: str = Field(pattern="^(voice|text)$")
    language_code: str
    raw_transcript: str
    edited_transcript: str | None = None
    requires_critical_confirmation: bool = False


class SpeechEvidenceRecord(BaseModel):
    """Typed transcription evidence record preserving raw vs normalized transcript separately.

    Note: ``language_detection_probability`` reflects language identification only and must
    never be interpreted as ASR word accuracy or transcription confidence.
    """

    turn_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    case_id: str
    case_revision: int = Field(ge=0)
    channel: str = Field(default="voice", pattern="^(voice|text)$")
    provider_name: str
    provider_model: str
    requested_language: str
    detected_language: str | None = None
    language_detection_probability: float | None = None
    raw_transcription: str
    normalized_transcription: str | None = None
    audio_duration_seconds: float | None = None
    processing_latency_ms: int = Field(ge=0)
    provider_request_id: str | None = None
    # Strictly populated only when the provider supplies genuine ASR confidence metadata.
    confidence_metadata: dict[str, float] | None = None
    processing_status: str = Field(
        default="completed",
        pattern="^(completed|failed|rejected_audio)$",
    )
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
