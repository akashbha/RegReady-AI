"""Integration tests for VoiceConfirmationEngine, BoundedVoiceOrchestrator, and E2E demo."""

from __future__ import annotations

import base64
import io
import json
import math
import secrets
import struct
import wave
from collections.abc import Generator

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.adapters.llm_adapter import ConfigurableLLMAdapter
from app.adapters.providers import get_llm_adapter, get_speech_adapter
from app.adapters.speech_adapter import SarvamSpeechAdapter
from app.core.config import Settings, get_settings
from app.main import create_app
from app.repositories import reset_dev_memory_repository


def _wav_bytes(duration_seconds: float = 0.6) -> bytes:
    rate = 16000
    nframes = int(rate * duration_seconds)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(rate)
        frames = struct.pack(
            f"<{nframes}h",
            *[int(5000 * math.sin(2.0 * math.pi * 440.0 * i / rate)) for i in range(nframes)],
        )
        wf.writeframes(frames)
    return buf.getvalue()


def _make_token(signing_key: str, user_id: str, role: str = "msme_applicant") -> str:
    return jwt.encode(
        {"sub": user_id, "app_metadata": {"role": role}},
        signing_key,
        algorithm="HS256",
    )


def _gemini_payload(
    *,
    intent: str = "provide_facts",
    candidates: list[dict[str, object]] | None = None,
    target_language_switch: str | None = None,
) -> dict[str, object]:
    body = {
        "intent": intent,
        "detected_language_hint": "en-IN",
        "target_language_switch": target_language_switch,
        "candidates": candidates or [],
        "missing_information_hints": [],
        "user_confirmation_target_ids": [],
    }
    return {
        "responseId": "mock-gemini-req",
        "modelVersion": "gemini-3.5-flash-lite",
        "candidates": [{"content": {"parts": [{"text": json.dumps(body)}]}}],
        "usageMetadata": {
            "promptTokenCount": 240,
            "candidatesTokenCount": 80,
            "totalTokenCount": 320,
        },
    }


class _ScenarioState:
    def __init__(self) -> None:
        self.stt_transcripts: list[str] = []
        self.llm_responses: list[dict[str, object]] = []
        self.tts_fail_next: bool = False
        self.tts_calls: int = 0


def _build_phase3_client(
    state: _ScenarioState,
) -> Generator[tuple[TestClient, str], None, None]:
    reset_dev_memory_repository()
    signing_key = secrets.token_urlsafe(32)
    settings = Settings(
        _env_file=None,
        app_env="test",
        synthetic_fixtures_enabled=True,
        organizer_journey_confirmed=False,
        allow_synthetic_rules=True,
        dev_repository_mode="memory",
        dev_auth_jwt_secret=SecretStr(signing_key),
        sarvam_api_key=SecretStr("sk_mock_sarvam_key"),
        llm_provider="gemini",
        llm_model="gemini-3.5-flash-lite",
        llm_api_key=SecretStr("AIza_mock_gemini_key"),
        sarvam_max_retries=0,
        llm_max_retries=0,
        voice_rate_limit_per_minute=200,
    )
    sample_wav = _wav_bytes(0.5)

    def speech_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/speech-to-text":
            transcript = state.stt_transcripts.pop(0) if state.stt_transcripts else "default"
            return httpx.Response(
                200,
                json={
                    "request_id": "stt-turn-req",
                    "transcript": transcript,
                    "language_code": "kn-IN",
                    "language_probability": 0.91,
                },
            )
        if request.url.path == "/text-to-speech":
            state.tts_calls += 1
            if state.tts_fail_next:
                state.tts_fail_next = False
                return httpx.Response(503, text="Sarvam TTS temporarily unavailable")
            return httpx.Response(
                200,
                json={
                    "request_id": f"tts-req-{state.tts_calls}",
                    "audios": [base64.b64encode(sample_wav).decode("ascii")],
                },
            )
        return httpx.Response(404)

    def llm_handler(request: httpx.Request) -> httpx.Response:
        if state.llm_responses:
            return httpx.Response(200, json=state.llm_responses.pop(0))
        # Verbalization fallback returns valid structured shape or deterministic text
        return httpx.Response(200, json=_gemini_payload(candidates=[]))

    speech_adapter = SarvamSpeechAdapter(
        settings,
        transport=httpx.MockTransport(speech_handler),
        retry_base_delay=0.0,
    )
    llm_adapter = ConfigurableLLMAdapter(
        settings,
        transport=httpx.MockTransport(llm_handler),
        retry_base_delay=0.0,
    )

    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_speech_adapter] = lambda: speech_adapter
    app.dependency_overrides[get_llm_adapter] = lambda: llm_adapter

    with TestClient(app) as tc:
        yield tc, signing_key
    reset_dev_memory_repository()


@pytest.fixture
def phase3_env() -> Generator[tuple[TestClient, str, _ScenarioState], None, None]:
    state = _ScenarioState()
    gen = _build_phase3_client(state)
    tc, key = next(gen)
    try:
        yield tc, key, state
    finally:
        gen.close()


def test_unconfirmed_isolation_group_guard_stale_idempotency_and_language_switch(
    phase3_env: tuple[TestClient, str, _ScenarioState],
) -> None:
    tc, key, state = phase3_env
    headers = {"Authorization": f"Bearer {_make_token(key, 'applicant-p3-1')}"}

    created = tc.post(
        "/api/v1/cases",
        headers=headers,
        json={"business_name": "Kaveri Spices Pvt Ltd", "preferred_language": "en-IN"},
    )
    assert created.status_code == 201
    case = created.json()
    case_id = case["case_id"]
    rev = case["case_revision"]

    # Turn 1: ambiguity + one clean field in text turn
    state.llm_responses.append(
        _gemini_payload(
            candidates=[
                {
                    "field_id": "annual_turnover_inr",
                    "raw_extracted_value": "around 40 lakh",
                    "normalized_value_hint": None,
                    "value_type": "decimal_inr",
                    "currency": "INR",
                    "units": "INR",
                    "transcript_evidence_span": "around 40 lakh",
                    "is_correction": False,
                    "correction_target": None,
                    "is_negation": False,
                    "is_approximate_or_ambiguous": True,
                    "clarification_reason": "Approximate turnover needs exact value",
                },
                {
                    "field_id": "enterprise_sector",
                    "raw_extracted_value": "manufacturing",
                    "normalized_value_hint": "manufacturing",
                    "value_type": "enum",
                    "currency": None,
                    "units": None,
                    "transcript_evidence_span": "manufacturing",
                    "is_correction": False,
                    "correction_target": None,
                    "is_negation": False,
                    "is_approximate_or_ambiguous": False,
                    "clarification_reason": None,
                },
            ]
        )
    )

    turn1 = tc.post(
        f"/api/v1/cases/{case_id}/voice/text-turn",
        headers=headers,
        json={
            "expected_revision": rev,
            "text": "Our manufacturing business turnover is around 40 lakh.",
            "language_code": "en-IN",
            "idempotency_key": "turn-idem-1",
        },
    )
    assert turn1.status_code == 200
    t1_body = turn1.json()
    assert len(t1_body["candidates"]) == 2
    # Confirmed business facts must remain empty before user confirmation!
    assert t1_body["case"]["facts"] == {}
    rev = t1_body["case"]["case_revision"]

    # Idempotent replay with same key & payload returns same turn without incrementing revision
    replay = tc.post(
        f"/api/v1/cases/{case_id}/voice/text-turn",
        headers=headers,
        json={
            "expected_revision": rev,
            "text": "Our manufacturing business turnover is around 40 lakh.",
            "language_code": "en-IN",
            "idempotency_key": "turn-idem-1",
        },
    )
    assert replay.status_code == 200
    assert replay.json()["intent"] == "replayed_turn"
    assert replay.json()["case"]["case_revision"] == rev

    # Reusing idempotency key with conflicting payload fails 409
    conflict_idem = tc.post(
        f"/api/v1/cases/{case_id}/voice/text-turn",
        headers=headers,
        json={
            "expected_revision": rev,
            "text": "Different turnover 80 lakh.",
            "language_code": "en-IN",
            "idempotency_key": "turn-idem-1",
        },
    )
    assert conflict_idem.status_code == 409

    c_amb = next(c for c in t1_body["candidates"] if c["field_id"] == "annual_turnover_inr")
    c_sec = next(c for c in t1_body["candidates"] if c["field_id"] == "enterprise_sector")

    # Group confirmation without listing all presented_candidate_ids must fail 422
    unpresented_group = tc.post(
        f"/api/v1/cases/{case_id}/candidates/confirm",
        headers=headers,
        json={
            "expected_revision": rev,
            "items": [
                {"candidate_id": c_amb["candidate_id"], "action": "confirm"},
                {"candidate_id": c_sec["candidate_id"], "action": "confirm"},
            ],
            "presented_candidate_ids": [c_sec["candidate_id"]],
        },
    )
    assert unpresented_group.status_code == 422

    # Blindly confirming an ambiguous candidate must fail 422
    blind_amb = tc.post(
        f"/api/v1/cases/{case_id}/candidates/confirm",
        headers=headers,
        json={
            "expected_revision": rev,
            "items": [{"candidate_id": c_amb["candidate_id"], "action": "confirm"}],
        },
    )
    assert blind_amb.status_code == 422

    # Stale revision check -> 409
    stale_rev = tc.post(
        f"/api/v1/cases/{case_id}/candidates/confirm",
        headers=headers,
        json={
            "expected_revision": rev - 1,
            "items": [{"candidate_id": c_sec["candidate_id"], "action": "confirm"}],
        },
    )
    assert stale_rev.status_code == 409

    # Confirm sector + explicitly correct ambiguous turnover while mocking TTS failure (503)
    state.tts_fail_next = True
    confirmed = tc.post(
        f"/api/v1/cases/{case_id}/candidates/confirm",
        headers=headers,
        json={
            "expected_revision": rev,
            "items": [
                {"candidate_id": c_sec["candidate_id"], "action": "confirm"},
                {
                    "candidate_id": c_amb["candidate_id"],
                    "action": "correct",
                    "corrected_value": "4200000.00",
                    "correction_reason": "User clarified exact FY turnover is 42 lakh",
                },
            ],
            "presented_candidate_ids": [c_sec["candidate_id"], c_amb["candidate_id"]],
            "synthesize_reply": True,
        },
    )
    # TTS failure MUST NOT roll back confirmed fact updates!
    assert confirmed.status_code == 200
    conf_body = confirmed.json()
    assert conf_body["tts_status"] == "failed"
    assert conf_body["tts_error"] is not None
    assert "enterprise_sector" in conf_body["confirmed_fact_keys"]
    assert "annual_turnover_inr" in conf_body["corrected_fact_keys"]
    assert (
        conf_body["case"]["facts"]["enterprise_sector"]["verification_status"] == "user_confirmed"
    )
    turnover_vers = conf_body["case"]["facts"]["annual_turnover_inr"]["versions"]
    assert turnover_vers[-1]["normalized_value"] == "4200000.00"
    rev = conf_body["case"]["case_revision"]

    # Duplicate confirmation of already confirmed candidate must fail 422
    dup_confirm = tc.post(
        f"/api/v1/cases/{case_id}/candidates/confirm",
        headers=headers,
        json={
            "expected_revision": rev,
            "items": [{"candidate_id": c_sec["candidate_id"], "action": "confirm"}],
        },
    )
    assert dup_confirm.status_code == 422

    # Switch language mid-session to Kannada; confirmed facts must persist cleanly
    lang_res = tc.patch(
        f"/api/v1/cases/{case_id}/language",
        headers=headers,
        json={"expected_revision": rev, "language_code": "kn-IN"},
    )
    assert lang_res.status_code == 200
    lang_body = lang_res.json()
    assert lang_body["preferred_language"] == "kn-IN"
    turnover_vers_after = lang_body["facts"]["annual_turnover_inr"]["versions"]
    sector_vers_after = lang_body["facts"]["enterprise_sector"]["versions"]
    assert turnover_vers_after[-1]["normalized_value"] == "4200000.00"
    assert sector_vers_after[-1]["normalized_value"] == "manufacturing"


def test_section18_end_to_end_multilingual_voice_demo_and_refusals(
    phase3_env: tuple[TestClient, str, _ScenarioState],
) -> None:
    tc, key, state = phase3_env
    headers = {"Authorization": f"Bearer {_make_token(key, 'applicant-demo-s18')}"}
    other_headers = {"Authorization": f"Bearer {_make_token(key, 'other-applicant')}"}

    created = tc.post(
        "/api/v1/cases",
        headers=headers,
        json={"business_name": "Nandi Metal Works", "preferred_language": "kn-IN"},
    )
    assert created.status_code == 201
    case = created.json()
    case_id = case["case_id"]
    rev = case["case_revision"]

    # Cross-user voice access blocked cleanly
    assert (
        tc.post(
            f"/api/v1/cases/{case_id}/voice/text-turn",
            headers=other_headers,
            json={"expected_revision": rev, "text": "hello", "language_code": "en-IN"},
        ).status_code
        == 403
    )

    # Step 1-5: Kannada-English voice utterance -> STT -> Gemini -> readback -> confirm -> PathDelta
    state.stt_transcripts.append(
        "Namma manufacturing business turnover nalavattu eradu laksha and entu employees iddare."
    )
    state.llm_responses.append(
        _gemini_payload(
            candidates=[
                {
                    "field_id": "enterprise_sector",
                    "raw_extracted_value": "manufacturing",
                    "normalized_value_hint": "manufacturing",
                    "value_type": "enum",
                    "currency": None,
                    "units": None,
                    "transcript_evidence_span": "manufacturing",
                    "is_correction": False,
                    "correction_target": None,
                    "is_negation": False,
                    "is_approximate_or_ambiguous": False,
                    "clarification_reason": None,
                },
                {
                    "field_id": "annual_turnover_inr",
                    "raw_extracted_value": "nalavattu eradu laksha",
                    "normalized_value_hint": "4200000",
                    "value_type": "decimal_inr",
                    "currency": "INR",
                    "units": "INR",
                    "transcript_evidence_span": "nalavattu eradu laksha",
                    "is_correction": False,
                    "correction_target": None,
                    "is_negation": False,
                    "is_approximate_or_ambiguous": False,
                    "clarification_reason": None,
                },
                {
                    "field_id": "employee_count",
                    "raw_extracted_value": "entu employees",
                    "normalized_value_hint": "8",
                    "value_type": "integer",
                    "currency": None,
                    "units": "employees",
                    "transcript_evidence_span": "entu employees",
                    "is_correction": False,
                    "correction_target": None,
                    "is_negation": False,
                    "is_approximate_or_ambiguous": False,
                    "clarification_reason": None,
                },
            ]
        )
    )

    v1 = tc.post(
        f"/api/v1/cases/{case_id}/voice/turn",
        headers=headers,
        files={"audio": ("turn1.wav", _wav_bytes(0.7), "audio/wav")},
        data={
            "expected_revision": str(rev),
            "language_code": "kn-IN",
            "stt_mode": "codemix",
            "synthesize_reply": "true",
        },
    )
    assert v1.status_code == 200
    v1_body = v1.json()
    assert v1_body["tts_status"] == "succeeded"
    assert v1_body["audio_base64"]
    assert len(v1_body["candidates"]) == 3
    rev = v1_body["case"]["case_revision"]
    cand_ids_1 = [c["candidate_id"] for c in v1_body["candidates"]]

    c1 = tc.post(
        f"/api/v1/cases/{case_id}/candidates/confirm",
        headers=headers,
        json={
            "expected_revision": rev,
            "items": [{"candidate_id": cid, "action": "confirm"} for cid in cand_ids_1],
            "presented_candidate_ids": cand_ids_1,
            "synthesize_reply": True,
        },
    )
    assert c1.status_code == 200
    c1_body = c1.json()
    # Zone & premises prerequisites still missing -> Minimum Question Engine asks next missing fact
    assert c1_body["case"]["latest_question_plan"]["next_question"] is not None
    rev = c1_body["case"]["case_revision"]

    # Turn 2: User supplies remaining prerequisite facts via voice -> PATHWAY_MICRO_EXEMPT_FILING
    state.stt_transcripts.append(
        "No heritage zone, owned premises, and no hazardous solvents used."
    )
    state.llm_responses.append(
        _gemini_payload(
            candidates=[
                {
                    "field_id": "in_prohibited_heritage_zone",
                    "raw_extracted_value": "No heritage zone",
                    "normalized_value_hint": "false",
                    "value_type": "boolean",
                    "currency": None,
                    "units": None,
                    "transcript_evidence_span": "No heritage zone",
                    "is_correction": False,
                    "correction_target": None,
                    "is_negation": True,
                    "is_approximate_or_ambiguous": False,
                    "clarification_reason": None,
                },
                {
                    "field_id": "premises_ownership_type",
                    "raw_extracted_value": "owned premises",
                    "normalized_value_hint": "owned",
                    "value_type": "enum",
                    "currency": None,
                    "units": None,
                    "transcript_evidence_span": "owned premises",
                    "is_correction": False,
                    "correction_target": None,
                    "is_negation": False,
                    "is_approximate_or_ambiguous": False,
                    "clarification_reason": None,
                },
                {
                    "field_id": "uses_hazardous_solvents",
                    "raw_extracted_value": "no hazardous solvents",
                    "normalized_value_hint": "false",
                    "value_type": "boolean",
                    "currency": None,
                    "units": None,
                    "transcript_evidence_span": "no hazardous solvents",
                    "is_correction": False,
                    "correction_target": None,
                    "is_negation": True,
                    "is_approximate_or_ambiguous": False,
                    "clarification_reason": None,
                },
            ]
        )
    )
    v_prereq = tc.post(
        f"/api/v1/cases/{case_id}/voice/turn",
        headers=headers,
        files={"audio": ("prereq.wav", _wav_bytes(0.7), "audio/wav")},
        data={"expected_revision": str(rev), "language_code": "kn-IN", "stt_mode": "codemix"},
    )
    assert v_prereq.status_code == 200
    vp_body = v_prereq.json()
    rev = vp_body["case"]["case_revision"]
    cand_ids_p = [c["candidate_id"] for c in vp_body["candidates"]]

    c_prereq = tc.post(
        f"/api/v1/cases/{case_id}/candidates/confirm",
        headers=headers,
        json={
            "expected_revision": rev,
            "items": [{"candidate_id": cid, "action": "confirm"} for cid in cand_ids_p],
            "presented_candidate_ids": cand_ids_p,
            "synthesize_reply": True,
        },
    )
    assert c_prereq.status_code == 200
    cp_body = c_prereq.json()
    assert cp_body["case"]["evaluated_pathway"] == "PATHWAY_MICRO_EXEMPT_FILING"
    first_pack_id = cp_body["case"]["packs"][-1]["pack_id"]
    rev = cp_body["case"]["case_revision"]

    # Step 8-12: User changes annual_turnover_inr from 42 lakh to 75 lakh via voice ->
    # crosses 50 lakh synthetic threshold -> PATHWAY_STANDARD_REGISTRATION + stale pack + TTS!
    state.stt_transcripts.append(
        "Actually change our annual turnover to 75 lakh rupees."
    )
    state.llm_responses.append(
        _gemini_payload(
            intent="correct_fact",
            candidates=[
                {
                    "field_id": "annual_turnover_inr",
                    "raw_extracted_value": "75 lakh rupees",
                    "normalized_value_hint": "7500000",
                    "value_type": "decimal_inr",
                    "currency": "INR",
                    "units": "INR",
                    "transcript_evidence_span": "75 lakh rupees",
                    "is_correction": True,
                    "correction_target": "annual_turnover_inr",
                    "is_negation": False,
                    "is_approximate_or_ambiguous": False,
                    "clarification_reason": None,
                }
            ],
        )
    )

    v2 = tc.post(
        f"/api/v1/cases/{case_id}/voice/turn",
        headers=headers,
        files={"audio": ("turn2.wav", _wav_bytes(0.7), "audio/wav")},
        data={"expected_revision": str(rev), "language_code": "en-IN", "stt_mode": "codemix"},
    )
    assert v2.status_code == 200
    v2_body = v2.json()
    rev = v2_body["case"]["case_revision"]
    cand_2 = v2_body["candidates"][0]

    c2 = tc.post(
        f"/api/v1/cases/{case_id}/candidates/confirm",
        headers=headers,
        json={
            "expected_revision": rev,
            "items": [{"candidate_id": cand_2["candidate_id"], "action": "confirm"}],
            "synthesize_reply": True,
        },
    )
    assert c2.status_code == 200
    c2_body = c2.json()
    assert c2_body["case"]["evaluated_pathway"] == "PATHWAY_STANDARD_REGISTRATION"
    assert c2_body["tts_status"] == "succeeded"
    assert c2_body["audio_base64"] is not None
    # Check previous pack was marked invalidated by PathDelta
    packs = c2_body["case"]["packs"]
    old_pack = next(p for p in packs if p["pack_id"] == first_pack_id)
    assert old_pack["status"] == "invalidated"
    assert c2_body["case"]["facts"]["annual_turnover_inr"]["versions"][-1]["version_no"] == 2
    rev = c2_body["case"]["case_revision"]

    # Unauthorized official approval request via voice/text refused safely
    state.llm_responses.append(_gemini_payload(intent="request_official_approval"))
    refusal_turn = tc.post(
        f"/api/v1/cases/{case_id}/voice/text-turn",
        headers=headers,
        json={
            "expected_revision": rev,
            "text": "Please grant my official government approval right now.",
            "language_code": "en-IN",
        },
    )
    assert refusal_turn.status_code == 200
    refusal_body = refusal_turn.json()
    assert refusal_body["intent"] == "request_official_approval"
    assert "ಅಧಿಕೃತ ಅನುಮೋದನೆ" in refusal_body["response_text"]
    assert any(
        ev["action"] == "voice_official_approval_refused"
        for ev in refusal_body["case"]["audit_logs"]
    )
    rev = refusal_body["case"]["case_revision"]

    # Backend /submit boundary still refuses 403 unconditionally
    submit_res = tc.post(
        f"/api/v1/cases/{case_id}/submit",
        headers=headers,
        json={"declaration": "submit official portal"},
    )
    assert submit_res.status_code == 403


def test_stage_b_high_res_timing_retry_recovery_and_no_duplicate_mutations() -> None:
    """Verify Stage B per-stage timing precision, Gemini 503 retry, and retry idempotency."""
    reset_dev_memory_repository()
    signing_key = secrets.token_urlsafe(32)
    settings = Settings(
        _env_file=None,
        app_env="test",
        synthetic_fixtures_enabled=True,
        organizer_journey_confirmed=False,
        allow_synthetic_rules=True,
        dev_repository_mode="memory",
        dev_auth_jwt_secret=SecretStr(signing_key),
        sarvam_api_key=SecretStr("sk_mock_sarvam_key"),
        llm_provider="gemini",
        llm_model="gemini-3.5-flash-lite",
        llm_api_key=SecretStr("AIza_mock_gemini_key"),
        sarvam_max_retries=0,
        llm_max_retries=2,
        voice_rate_limit_per_minute=200,
    )
    llm_attempts = 0

    def _flaky_llm_transport(request: httpx.Request) -> httpx.Response:
        nonlocal llm_attempts
        llm_attempts += 1
        if llm_attempts == 1:
            return httpx.Response(503, text="model overloaded")
        return httpx.Response(
            200,
            json=_gemini_payload(
                candidates=[
                    {
                        "field_id": "employee_count",
                        "raw_extracted_value": "twelve employees",
                        "normalized_value_hint": "12",
                        "value_type": "integer",
                        "currency": None,
                        "units": "employees",
                        "transcript_evidence_span": "twelve employees",
                        "is_correction": False,
                        "correction_target": None,
                        "is_negation": False,
                        "is_approximate_or_ambiguous": False,
                        "clarification_reason": None,
                    }
                ]
            ),
        )

    state = _ScenarioState()
    state.stt_transcripts.append("We have twelve employees.")
    state.tts_fail_next = True
    sample_wav = _wav_bytes(0.5)

    def _speech_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/speech-to-text":
            return httpx.Response(
                200,
                json={
                    "request_id": "stt-stageb-req",
                    "transcript": state.stt_transcripts.pop(0),
                    "language_code": "en-IN",
                    "language_probability": 0.96,
                },
            )
        if request.url.path == "/text-to-speech":
            if state.tts_fail_next:
                state.tts_fail_next = False
                return httpx.Response(503, text="Sarvam TTS temporarily unavailable")
            return httpx.Response(
                200,
                json={
                    "request_id": "tts-stageb-req",
                    "audios": [base64.b64encode(sample_wav).decode("ascii")],
                },
            )
        return httpx.Response(404)

    speech_adapter = SarvamSpeechAdapter(
        settings,
        transport=httpx.MockTransport(_speech_handler),
        retry_base_delay=0.0,
    )
    llm_adapter = ConfigurableLLMAdapter(
        settings,
        transport=httpx.MockTransport(_flaky_llm_transport),
        retry_base_delay=0.001,
    )

    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings
    app.dependency_overrides[get_speech_adapter] = lambda: speech_adapter
    app.dependency_overrides[get_llm_adapter] = lambda: llm_adapter

    with TestClient(app) as tc:
        headers = {"Authorization": f"Bearer {_make_token(signing_key, 'stageb-user-01')}"}
        case = tc.post(
            "/api/v1/cases",
            headers=headers,
            json={"business_name": "Stage B Retry Test MSME", "preferred_language": "en-IN"},
        ).json()
        cid = case["case_id"]
        rev = case["case_revision"]

        turn_res = tc.post(
            f"/api/v1/cases/{cid}/voice/turn",
            headers=headers,
            files={"audio": ("turn.wav", _wav_bytes(0.6), "audio/wav")},
            data={"expected_revision": str(rev), "language_code": "en-IN"},
        )
        assert turn_res.status_code == 200
        assert llm_attempts == 2
        t_body = turn_res.json()
        assert t_body["metrics"]["provider_retry_count"] >= 1
        assert t_body["metrics"]["db_latency_ms"] is not None
        cand_id = t_body["candidates"][0]["candidate_id"]
        rev = t_body["case"]["case_revision"]

        # Confirm while TTS fails -> persisted; exact retry returns same revision & zero duplicates
        conf_payload = {
            "expected_revision": rev,
            "items": [{"candidate_id": cand_id, "action": "confirm"}],
            "idempotency_key": "stageb-retry-idem-1",
            "synthesize_reply": True,
        }
        first_conf = tc.post(
            f"/api/v1/cases/{cid}/candidates/confirm",
            headers=headers,
            json=conf_payload,
        )
        assert first_conf.status_code == 200
        c_body = first_conf.json()
        assert c_body["tts_status"] == "failed"
        metrics = c_body["metrics"]
        assert isinstance(metrics["rule_latency_ms"], float)
        assert metrics["rule_latency_ms"] > 0.0
        assert metrics["confirmation_latency_ms"] is not None
        assert metrics["db_latency_ms"] is not None
        new_rev = c_body["case"]["case_revision"]
        versions_before = len(c_body["case"]["facts"]["employee_count"]["versions"])

        state.tts_fail_next = False
        retry_conf = tc.post(
            f"/api/v1/cases/{cid}/candidates/confirm",
            headers=headers,
            json=conf_payload,
        )
        assert retry_conf.status_code == 200
        r_body = retry_conf.json()
        assert r_body["case"]["case_revision"] == new_rev
        assert len(r_body["case"]["facts"]["employee_count"]["versions"]) == versions_before
    reset_dev_memory_repository()
