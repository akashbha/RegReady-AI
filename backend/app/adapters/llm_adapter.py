"""Configurable LLM provider adapter for structured extraction and grounded explanations."""

from typing import Any, Protocol

from pydantic import BaseModel

from app.adapters.base import ProviderState, ServiceStatusItem
from app.core.config import Settings
from app.core.exceptions import ProviderUnconfiguredError


class LLMExtractionResponse(BaseModel):
    """Structured LLM extraction metadata including real observed token usage."""

    raw_payload: dict[str, Any]
    provider: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    latency_ms: int


class LLMProvider(Protocol):
    """Interface for replaceable structured extraction and explanation LLM providers."""

    def get_status(self) -> ServiceStatusItem:
        """Report honest configuration readiness."""
        ...

    async def extract_structured(
        self, system_prompt: str, user_input: str, json_schema: dict[str, Any]
    ) -> LLMExtractionResponse:
        """Extract typed candidate facts without making regulatory eligibility decisions."""
        ...


class ConfigurableLLMAdapter:
    """Provider-agnostic LLM adapter configured via environment variables."""

    def __init__(self, settings: Settings):
        self._settings = settings

    def get_status(self) -> ServiceStatusItem:
        if self._settings.is_llm_configured:
            return ServiceStatusItem(
                service_name="llm",
                provider=self._settings.llm_provider,
                status=ProviderState.CONFIGURED,
                detail=(
                    f"Model '{self._settings.llm_model}' configured; "
                    "Phase 3 extraction integration pending."
                ),
                required_env_vars=["LLM_PROVIDER", "LLM_MODEL", "LLM_API_KEY"],
            )
        return ServiceStatusItem(
            service_name="llm",
            provider=self._settings.llm_provider or "unconfigured",
            status=ProviderState.UNCONFIGURED,
            detail="LLM_PROVIDER, LLM_MODEL, or LLM_API_KEY is not set.",
            required_env_vars=["LLM_PROVIDER", "LLM_MODEL", "LLM_API_KEY"],
        )

    async def extract_structured(
        self, system_prompt: str, user_input: str, json_schema: dict[str, Any]
    ) -> LLMExtractionResponse:
        if not self._settings.is_llm_configured:
            raise ProviderUnconfiguredError("llm", "LLM_PROVIDER, LLM_MODEL, and LLM_API_KEY")
        raise NotImplementedError("Live LLM extraction is scheduled for Phase 3.")
