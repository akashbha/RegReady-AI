"""Shared pytest fixtures for RegReady AI Phase 1 backend tests."""

from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import create_app


@pytest.fixture
def unconfigured_settings() -> Settings:
    """Settings with all external service credentials explicitly unset."""
    return Settings(
        _env_file=None,
        app_env="test",
        synthetic_fixtures_enabled=True,
        organizer_journey_confirmed=False,
        supabase_url="",
        supabase_anon_key=None,
        supabase_service_role_key=None,
        supabase_jwt_secret=None,
        sarvam_api_key=None,
        llm_provider="unconfigured",
        llm_api_key=None,
        llm_model="",
    )


@pytest.fixture
def client(unconfigured_settings: Settings) -> Generator[TestClient, None, None]:
    """FastAPI TestClient bound to deterministic unconfigured settings."""
    app = create_app(unconfigured_settings)
    app.dependency_overrides[get_settings] = lambda: unconfigured_settings
    with TestClient(app) as test_client:
        yield test_client
