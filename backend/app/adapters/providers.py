"""FastAPI dependency providers for Sarvam Speech and Configurable LLM adapters."""

from typing import Annotated

from fastapi import Depends, Request

from app.adapters.llm_adapter import ConfigurableLLMAdapter
from app.adapters.speech_adapter import SarvamSpeechAdapter
from app.adapters.storage import PrivateDocumentStorage, get_private_storage_adapter
from app.core.config import Settings, get_settings


def get_speech_adapter(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> SarvamSpeechAdapter:
    """Return app-scoped SarvamSpeechAdapter matching active settings."""
    app_settings = getattr(request.app.state, "settings", None)
    adapter = getattr(request.app.state, "speech_adapter", None)
    if adapter is not None and app_settings is settings:
        return adapter
    return SarvamSpeechAdapter(settings)


def get_llm_adapter(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> ConfigurableLLMAdapter:
    """Return app-scoped ConfigurableLLMAdapter matching active settings."""
    app_settings = getattr(request.app.state, "settings", None)
    adapter = getattr(request.app.state, "llm_adapter", None)
    if adapter is not None and app_settings is settings:
        return adapter
    return ConfigurableLLMAdapter(settings)


def get_storage_adapter(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> PrivateDocumentStorage:
    """Return app-scoped private document storage adapter; never bypasses prod checks."""
    app_settings = getattr(request.app.state, "settings", None)
    adapter = getattr(request.app.state, "storage_adapter", None)
    if adapter is not None and app_settings is settings:
        return adapter
    return get_private_storage_adapter(settings)
