"""Application configuration backed by environment variables.

All sensitive credentials use ``SecretStr`` so they are masked in representations,
exception tracebacks, and health diagnostics.
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime settings for RegReady AI."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "RegReady AI"
    app_version: str = "0.1.0"
    app_env: Literal["development", "test", "staging", "production"] = "development"
    log_level: str = "INFO"

    # Regulatory fixture governance
    synthetic_fixtures_enabled: bool = True
    organizer_journey_confirmed: bool = False

    # CORS
    allowed_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Supabase
    supabase_url: str = ""
    supabase_anon_key: SecretStr | None = None
    supabase_service_role_key: SecretStr | None = None
    supabase_jwt_secret: SecretStr | None = None
    supabase_storage_docs_bucket: str = "msme-documents"
    supabase_storage_packs_bucket: str = "readiness-artifacts"
    database_url: SecretStr | None = None

    # Sarvam Speech Provider
    sarvam_api_key: SecretStr | None = None
    sarvam_base_url: str = "https://api.sarvam.ai"

    # Configurable LLM Provider
    llm_provider: str = "unconfigured"
    llm_api_key: SecretStr | None = None
    llm_base_url: str = ""
    llm_model: str = ""

    # Upload & Audio limits
    max_document_bytes: int = Field(default=10 * 1024 * 1024, ge=1024)
    max_audio_bytes: int = Field(default=15 * 1024 * 1024, ge=1024)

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
    def is_supabase_configured(self) -> bool:
        """True only when Supabase URL and at least anon or service key are set."""
        return bool(self.supabase_url.strip()) and (
            self._has_secret(self.supabase_anon_key)
            or self._has_secret(self.supabase_service_role_key)
        )

    @computed_field
    @property
    def is_supabase_auth_configured(self) -> bool:
        """True when Supabase JWT verification secret is configured."""
        return self._has_secret(self.supabase_jwt_secret)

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
            self.supabase_jwt_secret,
            self.database_url,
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
