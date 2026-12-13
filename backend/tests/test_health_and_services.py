"""Tests for liveness, honest unconfigured service reporting, and empty eval state."""

import pytest
from fastapi.testclient import TestClient

from app.adapters.base import ProviderState
from app.adapters.llm_adapter import ConfigurableLLMAdapter
from app.adapters.speech_adapter import SarvamSpeechAdapter
from app.core.config import Settings
from app.core.exceptions import ProviderUnconfiguredError


def test_health_endpoint_reports_synthetic_governance(client: TestClient) -> None:
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["synthetic_fixtures_enabled"] is True
    assert data["organizer_journey_confirmed"] is False


def test_services_health_explicitly_reports_unconfigured(client: TestClient) -> None:
    response = client.get("/api/v1/health/services")
    assert response.status_code == 200
    payload = response.json()
    assert payload["overall_mode"] == "synthetic_prototype"
    services = {item["service_name"]: item for item in payload["services"]}
    assert set(services.keys()) == {
        "supabase_platform",
        "supabase_auth_jwt",
        "speech",
        "llm",
    }
    for service in services.values():
        assert service["status"] == ProviderState.UNCONFIGURED.value


@pytest.mark.asyncio
async def test_unconfigured_adapters_raise_explicit_error(unconfigured_settings: Settings) -> None:
    speech = SarvamSpeechAdapter(unconfigured_settings)
    llm = ConfigurableLLMAdapter(unconfigured_settings)

    with pytest.raises(ProviderUnconfiguredError) as speech_err:
        await speech.transcribe(b"dummy-audio", "hi-IN")
    assert "SARVAM_API_KEY" in speech_err.value.message

    with pytest.raises(ProviderUnconfiguredError) as llm_err:
        await llm.extract_structured("sys", "user", {})
    assert "LLM_API_KEY" in llm_err.value.message


def test_evaluation_runs_never_fabricate_metrics(client: TestClient) -> None:
    response = client.get("/api/v1/evaluation/runs")
    assert response.status_code == 200
    data = response.json()
    assert data["metrics_available"] is False
    assert data["runs"] == []
