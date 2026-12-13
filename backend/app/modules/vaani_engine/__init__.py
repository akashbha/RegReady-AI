"""Contracts for VaaniEngine: multilingual voice intake and critical-fact confirmation."""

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
    LanguageOption(code="ta-IN", display_name="Tamil", native_name="தமிழ்"),
    LanguageOption(code="te-IN", display_name="Telugu", native_name="తెలుగు"),
    LanguageOption(code="bn-IN", display_name="Bengali", native_name="বাংলা"),
    LanguageOption(code="mr-IN", display_name="Marathi", native_name="मराठी"),
    LanguageOption(code="kn-IN", display_name="Kannada", native_name="ಕನ್ನಡ"),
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
