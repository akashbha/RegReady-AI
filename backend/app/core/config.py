"""Application configuration backed by environment variables.

All sensitive credentials use ``SecretStr`` so they are masked in representations,
exception tracebacks, and health diagnostics.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict

_BACKEND_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"


class Settings(BaseSettings):
    """Typed runtime settings for RegReady AI."""

    model_config = SettingsConfigDict(
        env_file=(_BACKEND_ENV_FILE, ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "RegReady AI"
    app_version: str = "0.2.0"
    app_env: Literal["development", "test", "staging", "production"] = "development"
    log_level: str = "INFO"

    # Regulatory fixture governance
    synthetic_fixtures_enabled: bool = True
    organizer_journey_confirmed: bool = False
    allow_synthetic_rules: bool = True

    # Repository mode for local dev/test when Supabase DB is not connected.
    # Ignored in staging/production where missing persistence fails closed.
    dev_repository_mode: Literal["disabled", "memory"] = "memory"

    # Optional explicit HS256 JWT secret strictly for local dev/test verification.
    # Never honored in staging/production.
    dev_auth_jwt_secret: SecretStr | None = None

    # CORS
    allowed_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Supabase (supports both legacy anon/service_role and publishable/secret keys)
    supabase_url: str = ""
    supabase_anon_key: SecretStr | None = None
    supabase_service_role_key: SecretStr | None = None
    supabase_publishable_key: SecretStr | None = None
    supabase_secret_key: SecretStr | None = None
    supabase_jwt_secret: SecretStr | None = None
    supabase_jwks_url: str = ""
    supabase_jwt_audience: str = "authenticated"
    supabase_jwt_issuer: str = ""
    supabase_storage_docs_bucket: str = "msme-documents"
    supabase_storage_packs_bucket: str = "readiness-artifacts"
    database_url: SecretStr | None = None
    app_database_url: SecretStr | None = None
    supabase_pg_sslrootcert: str = ""

    # Sarvam Speech Provider
    sarvam_api_key: SecretStr | None = None
    sarvam_base_url: str = "https://api.sarvam.ai"
    sarvam_stt_model: str = "saaras:v4"
    sarvam_stt_mode: str = "codemix"
    sarvam_tts_model: str = "bulbul:v4-flash"
    sarvam_tts_speaker_en: str = "simran_en_customer"
    sarvam_tts_speaker_hi: str = "kavya_hi_conversational"
    sarvam_tts_speaker_kn: str = "shubh_enhi_ads"
    sarvam_timeout_seconds: float = Field(default=20.0, ge=1.0, le=120.0)
    sarvam_max_retries: int = Field(default=2, ge=0, le=5)
    enable_voice_streaming: bool = False

    # Configurable LLM Provider
    llm_provider: str = "unconfigured"
    llm_api_key: SecretStr | None = None
    llm_base_url: str = ""
    llm_model: str = ""
    llm_embedding_model: str = "gemini-embedding-2"
    llm_embedding_dimension: int = Field(default=1536, ge=128, le=4096)
    llm_timeout_seconds: float = Field(default=20.0, ge=1.0, le=120.0)
    llm_max_retries: int = Field(default=2, ge=0, le=5)

    # Upload, PDF, Audio & Rate Limits
    max_document_bytes: int = Field(default=10 * 1024 * 1024, ge=1024)
    max_pdf_pages: int = Field(default=50, ge=1, le=200)
    max_audio_bytes: int = Field(default=5 * 1024 * 1024, ge=1024)
    min_audio_duration_seconds: float = Field(default=0.25, ge=0.05)
    max_audio_duration_seconds: float = Field(default=30.0, ge=1.0, le=60.0)
    silence_rms_threshold: float = Field(default=0.002, ge=0.0)
    voice_rate_limit_per_minute: int = Field(default=30, ge=1)

    @computed_field
    @property
    def cors_origins(self) -> list[str]:
        """Return sanitized list of allowed CORS origins."""
        return [origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()]

    @staticmethod
    def _has_secret(value: SecretStr | None) -> bool:
        return bool(value and value.get_secret_value().strip())

    @computed_field
    @property
    def is_production_like(self) -> bool:
        """True in staging or production environments where fail-closed rules apply."""
        return self.app_env in {"staging", "production"}

    @computed_field
    @property
    def resolved_jwks_url(self) -> str:
        """Return explicit JWKS URL or Supabase standard JWKS discovery URL if configured."""
        if self.supabase_jwks_url.strip():
            return self.supabase_jwks_url.strip()
        if self.supabase_url.strip():
            return f"{self.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"
        return ""

    @computed_field
    @property
    def resolved_jwt_issuer(self) -> str:
        """Return explicit JWT issuer or Supabase Auth issuer URL if configured."""
        if self.supabase_jwt_issuer.strip():
            return self.supabase_jwt_issuer.strip().rstrip("/")
        if self.supabase_url.strip():
            return f"{self.supabase_url.rstrip('/')}/auth/v1"
        return ""

    @computed_field
    @property
    def is_supabase_configured(self) -> bool:
        """True when Supabase URL and either legacy or publishable/secret keys are set."""
        return bool(self.supabase_url.strip()) and any(
            [
                self._has_secret(self.supabase_anon_key),
                self._has_secret(self.supabase_service_role_key),
                self._has_secret(self.supabase_publishable_key),
                self._has_secret(self.supabase_secret_key),
            ]
        )

    @computed_field
    @property
    def is_supabase_auth_configured(self) -> bool:
        """True when HS256 secret, JWKS URL, or dev test JWT secret (dev/test only) is set."""
        if self._has_secret(self.supabase_jwt_secret) or bool(self.resolved_jwks_url):
            return True
        if not self.is_production_like and self._has_secret(self.dev_auth_jwt_secret):
            return True
        return False

    @computed_field
    @property
    def is_dev_memory_repository_active(self) -> bool:
        """Explicit development-only persistence fallback; always False in staging/production."""
        if self.is_production_like:
            return False
        return not self.is_supabase_configured and self.dev_repository_mode == "memory"

    @computed_field
    @property
    def can_use_synthetic_rules(self) -> bool:
        """Prevent synthetic rules from activating in real or production regulatory contexts."""
        if self.is_production_like or self.organizer_journey_confirmed:
            return False
        return self.synthetic_fixtures_enabled and self.allow_synthetic_rules

    @computed_field
    @property
    def is_sarvam_configured(self) -> bool:
        """True only when a non-empty Sarvam API key is configured."""
        return self._has_secret(self.sarvam_api_key)

    @computed_field
    @property
    def is_llm_configured(self) -> bool:
        """True only when an LLM provider, model, and API key are configured."""
        return (
            self.llm_provider.strip().lower() not in {"", "unconfigured", "none"}
            and bool(self.llm_model.strip())
            and self._has_secret(self.llm_api_key)
        )

    def configured_secrets(self) -> list[str]:
        """Return raw secret strings strictly for internal log-redaction filtering."""
        candidates = [
            self.supabase_anon_key,
            self.supabase_service_role_key,
            self.supabase_publishable_key,
            self.supabase_secret_key,
            self.supabase_jwt_secret,
            self.dev_auth_jwt_secret,
            self.database_url,
            self.app_database_url,
            self.sarvam_api_key,
            self.llm_api_key,
        ]
        return [
            item.get_secret_value()
            for item in candidates
            if item is not None and item.get_secret_value().strip()
        ]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached settings instance."""
    return Settings()
