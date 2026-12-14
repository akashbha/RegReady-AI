"""Opt-in live integration tests exercising genuine Sarvam AI and Google Gemini APIs."""

from __future__ import annotations

import secrets
from decimal import Decimal

import jwt
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.adapters.base import ProviderState
from app.adapters.llm_adapter import ConfigurableLLMAdapter
from app.adapters.speech_adapter import SarvamSpeechAdapter
from app.core.config import get_settings
from app.main import create_app
from app.modules.synthetic_journey import build_synthetic_rule_manifest
from app.modules.vaani_engine.audio import validate_audio_upload
from app.modules.vaani_engine.extraction import extract_candidate_facts_with_llm
from app.repositories import reset_dev_memory_repository


@pytest.mark.asyncio
async def test_live_sarvam_tts_to_stt_roundtrip_trilingual() -> None:
    settings = get_settings()
    if not settings.is_sarvam_configured:
        pytest.fail("SARVAM_API_KEY not configured in backend/.env for live provider suite.")

    adapter = SarvamSpeechAdapter(settings)
    samples = [
        ("en-IN", "Our manufacturing unit annual turnover is forty two lakh rupees."),
        ("hi-IN", "हमारा सालाना टर्नओवर बयालीस लाख रुपये है और आठ कर्मचारी काम करते हैं।"),
        ("kn-IN", "ನಮ್ಮ ವಾರ್ಷಿಕ ವಹಿವಾಟು ನಲವತ್ತೆರಡು ಲಕ್ಷ ರೂಪಾಯಿ ಮತ್ತು ಎಂಟು ಉದ್ಯೋಗಿಗಳು ಇದ್ದಾರೆ."),
    ]
    for lang, phrase in samples:
        tts_res = await adapter.synthesize(phrase, language_code=lang)
        assert tts_res.audio_bytes[:4] == b"RIFF"
        assert tts_res.latency_ms > 0

        info = validate_audio_upload(
            filename=f"live_{lang}.wav",
            mime_type="audio/wav",
            content=tts_res.audio_bytes,
            settings=settings,
        )
        assert info.duration_seconds is not None and info.duration_seconds > 0.5

        stt_res = await adapter.transcribe(
            tts_res.audio_bytes,
            language_code=lang,
            mime_type="audio/wav",
            filename=f"live_{lang}.wav",
            mode="codemix",
        )
        assert stt_res.transcript.strip()
        assert stt_res.request_id is not None
        assert stt_res.latency_ms > 0


@pytest.mark.asyncio
async def test_live_gemini_structured_extraction() -> None:
    settings = get_settings()
    if not settings.is_llm_configured:
        pytest.fail("LLM_API_KEY not configured in backend/.env for live provider suite.")

    llm = ConfigurableLLMAdapter(settings)
    manifest = build_synthetic_rule_manifest()
    res = await extract_candidate_facts_with_llm(
        llm_adapter=llm,
        manifest=manifest,
        transcript=(
            "We run a manufacturing business with annual turnover of forty-two lakh rupees "
            "and eight employees."
        ),
        turn_id="live-turn-1",
        case_revision=1,
    )
    assert res.total_tokens > 0
    assert res.latency_ms > 0
    by_key = {c.field_id: c for c in res.candidates}
    assert by_key["enterprise_sector"].normalized_value == "manufacturing"
    assert Decimal(str(by_key["annual_turnover_inr"].normalized_value)) == Decimal("4200000.00")
    assert by_key["employee_count"].normalized_value == 8


def test_live_provider_health_probe_endpoint_never_leaks_secrets() -> None:
    settings = get_settings()
    if not (settings.is_sarvam_configured and settings.is_llm_configured):
        pytest.fail("Sarvam and Gemini keys required in backend/.env for live probe test.")

    reset_dev_memory_repository()
    signing_key = secrets.token_urlsafe(32)
    test_settings = settings.model_copy(
        update={
            "dev_repository_mode": "memory",
            "dev_auth_jwt_secret": SecretStr(signing_key),
        }
    )
    token = jwt.encode(
        {"sub": "live-probe-tester", "app_metadata": {"role": "msme_applicant"}},
        signing_key,
        algorithm="HS256",
    )

    app = create_app(test_settings)
    app.dependency_overrides[get_settings] = lambda: test_settings
    with TestClient(app) as tc:
        res = tc.post(
            "/api/v1/health/providers/probe",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert res.status_code == 200
        body = res.json()
        raw_text = res.text
        assert settings.sarvam_api_key.get_secret_value() not in raw_text  # type: ignore[union-attr]
        assert settings.llm_api_key.get_secret_value() not in raw_text  # type: ignore[union-attr]

        assert body["speech"]["status"] == ProviderState.REACHABLE.value
        assert body["llm"]["status"] == ProviderState.REACHABLE.value


@pytest.mark.asyncio
async def test_live_stage_b_multilingual_webm_voice_to_pathdelta_and_tts() -> None:
    """Genuine live Stage B E2E test: WebM/Opus -> Sarvam STT -> Gemini -> Confirm -> TTS."""
    import io

    import av

    settings = get_settings()
    if not (settings.is_sarvam_configured and settings.is_llm_configured):
        pytest.fail("Sarvam and Gemini keys required in backend/.env for Stage B live E2E test.")

    speech = SarvamSpeechAdapter(settings)
    # 1. Synthesize real Hindi speech WAV -> transcode into WebM/Opus via PyAV
    tts_hindi = await speech.synthesize(
        "हमारी मैन्युफैक्चरिंग यूनिट का सालाना टर्नओवर बयालीस लाख रुपये है और आठ कर्मचारी हैं।",
        language_code="hi-IN",
    )
    webm_buf = io.BytesIO()
    resampler = av.AudioResampler(format="fltp", layout="mono", rate=48000)
    with av.open(io.BytesIO(tts_hindi.audio_bytes), format="wav") as in_c:
        with av.open(webm_buf, mode="w", format="webm") as out_c:
            out_s = out_c.add_stream("libopus", rate=48000)
            out_s.layout = "mono"
            for frame in in_c.decode(audio=0):
                for rf in resampler.resample(frame):
                    for pkt in out_s.encode(rf):
                        out_c.mux(pkt)
            for rf in resampler.resample(None):
                for pkt in out_s.encode(rf):
                    out_c.mux(pkt)
            for pkt in out_s.encode(None):
                out_c.mux(pkt)
    webm_bytes = webm_buf.getvalue()

    reset_dev_memory_repository()
    signing_key = secrets.token_urlsafe(32)
    test_settings = settings.model_copy(
        update={
            "dev_repository_mode": "memory",
            "dev_auth_jwt_secret": SecretStr(signing_key),
            "supabase_url": "",
            "supabase_publishable_key": None,
            "supabase_secret_key": None,
            "app_database_url": None,
        }
    )
    token = jwt.encode(
        {"sub": "live-stageb-e2e-user", "app_metadata": {"role": "msme_applicant"}},
        signing_key,
        algorithm="HS256",
    )
    app = create_app(test_settings)
    app.dependency_overrides[get_settings] = lambda: test_settings
    headers = {"Authorization": f"Bearer {token}"}

    with TestClient(app) as tc:
        c_res = tc.post(
            "/api/v1/cases",
            headers=headers,
            json={"business_name": "Stage B Live Hindi MSME", "preferred_language": "hi-IN"},
        )
        assert c_res.status_code == 201
        cid = c_res.json()["case_id"]
        rev = c_res.json()["case_revision"]

        # Send WebM audio through FastAPI /voice/turn -> real PyAV decode + Sarvam STT + Gemini
        v_res = tc.post(
            f"/api/v1/cases/{cid}/voice/turn",
            headers=headers,
            files={"audio": ("hindi_turn.webm", webm_bytes, "audio/webm;codecs=opus")},
            data={"expected_revision": str(rev), "language_code": "hi-IN", "stt_mode": "codemix"},
        )
        assert v_res.status_code == 200, v_res.text
        v_body = v_res.json()
        assert v_body["metrics"]["stt_latency_ms"] > 0
        assert v_body["metrics"]["llm_latency_ms"] > 0
        assert len(v_body["candidates"]) >= 2

        by_field = {c["field_id"]: c for c in v_body["candidates"]}
        assert "annual_turnover_inr" in by_field
        assert Decimal(str(by_field["annual_turnover_inr"]["normalized_value"])) == Decimal(
            "4200000.00"
        )
        rev = v_body["case"]["case_revision"]

        # Confirm extracted candidates -> high-res rule timing + PathDelta + Sarvam TTS explanation
        c_ids = [c["candidate_id"] for c in v_body["candidates"]]
        conf_res = tc.post(
            f"/api/v1/cases/{cid}/candidates/confirm",
            headers=headers,
            json={
                "expected_revision": rev,
                "items": [{"candidate_id": cid_item, "action": "confirm"} for cid_item in c_ids],
                "presented_candidate_ids": c_ids,
                "synthesize_reply": True,
            },
        )
        assert conf_res.status_code == 200, conf_res.text
        conf_body = conf_res.json()
        assert conf_body["tts_status"] == "succeeded"
        assert conf_body["audio_base64"] is not None
        assert isinstance(conf_body["metrics"]["rule_latency_ms"], float)
        assert conf_body["metrics"]["rule_latency_ms"] > 0.0
    reset_dev_memory_repository()
    reset_dev_memory_repository()
