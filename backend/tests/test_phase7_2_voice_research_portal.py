"""Phase 7.2 backend tests for the Human Voice Research & Recording Portal."""

from __future__ import annotations

import io
import math
import struct
import wave

import jwt
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.core.security import UserRole
from app.main import create_app
from app.modules.voice_research import reset_voice_research_store


def _dummy_wav(duration_sec: float = 0.8) -> bytes:
    sr = 16000
    n = int(sr * duration_sec)
    frames = b"".join(
        struct.pack("<h", int(12000 * math.sin(2.0 * math.pi * 310.0 * (i / sr)))) for i in range(n)
    )
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(frames)
    return buf.getvalue()


def _settings() -> Settings:
    return Settings(
        _env_file=None,
        app_env="test",
        dev_repository_mode="memory",
        synthetic_fixtures_enabled=True,
        organizer_journey_confirmed=False,
        allow_synthetic_rules=True,
        supabase_url="",
        supabase_publishable_key="",
        supabase_secret_key="",
        database_url="",
        app_database_url="",
        supabase_jwt_secret="test-phase72-portal-jwt-secret-32chars!",  # noqa: S106
        llm_provider="none",
        sarvam_api_key="",
    )


def _mint(settings: Settings, uid: str, role: UserRole) -> str:
    secret = settings.supabase_jwt_secret.get_secret_value()  # type: ignore[union-attr]
    return jwt.encode(
        {
            "sub": uid,
            "role": "authenticated",
            "app_metadata": {"role": role.value},
            "aud": "authenticated",
            "exp": 9999999999,
        },
        secret,
        algorithm="HS256",
    )


def test_voice_research_portal_lifecycle_security_and_withdrawal() -> None:
    reset_voice_research_store()
    cfg = _settings()
    app = create_app(cfg)
    app.dependency_overrides[get_settings] = lambda: cfg
    client = TestClient(app)

    adm_tok = _mint(cfg, "00000000-0000-4000-8000-000000000a01", UserRole.ADMIN)
    app_tok = _mint(cfg, "00000000-0000-4000-8000-000000000b01", UserRole.MSME_APPLICANT)
    h_admin = {"Authorization": f"Bearer {adm_tok}"}
    h_app = {"Authorization": f"Bearer {app_tok}"}

    # 1. Applicant cannot access admin dashboard or create invitations
    assert client.get("/api/v1/admin/voice-research/overview", headers=h_app).status_code == 403
    assert (
        client.post("/api/v1/admin/voice-research/invitations", headers=h_app, json={}).status_code
        == 403
    )

    # 2. Admin creates SPK-01 (dev) invitation with canonical prompt VB-EN-01
    inv1_res = client.post(
        "/api/v1/admin/voice-research/invitations",
        headers=h_admin,
        json={
            "speaker_label": "SPK-01",
            "split": "dev",
            "language_codes": ["en-IN"],
            "utterance_ids": ["VB-EN-01", "VB-EN-02"],
            "expires_in_hours": 24,
        },
    )
    assert inv1_res.status_code == 201, inv1_res.text
    inv1 = inv1_res.json()
    tok1 = inv1["invitation_token"]
    h_tok1 = {"X-Invitation-Token": tok1}

    # 3. Admin cannot assign SPK-01 to held_out (split isolation)
    bad_split = client.post(
        "/api/v1/admin/voice-research/invitations",
        headers=h_admin,
        json={
            "speaker_label": "SPK-01",
            "split": "held_out",
            "language_codes": ["en-IN"],
            "utterance_ids": ["VB-EN-09"],
        },
    )
    assert bad_split.status_code == 422

    # 4. Volunteer session exposes safe volunteer view (no expected_facts or eval labels)
    sess = client.post("/api/v1/voice-research/session", json={"invitation_token": tok1})
    assert sess.status_code == 200
    sdata = sess.json()
    assert sdata["speaker_label"] == "SPK-01"
    assert sdata["consent_completed"] is False
    assert "expected_facts" not in str(sdata["assignments"])
    aid = sdata["assignments"][0]["assignment_id"]

    # 5. Upload blocked before explicit consent
    pre_up = client.post(
        "/api/v1/voice-research/recordings",
        headers=h_tok1,
        data={"assignment_id": aid, "idempotency_key": "k-1"},
        files={"audio_file": ("spk01.wav", _dummy_wav(), "audio/wav")},
    )
    assert pre_up.status_code == 422

    # 6. Partial consent rejected
    bad_c = client.post(
        "/api/v1/voice-research/consent",
        headers=h_tok1,
        json={
            "age_18_plus": True,
            "voluntary": True,
            "usage_understood": True,
            "external_ai_disclosure": False,
            "fictional_data_only": True,
            "withdrawal_understood": True,
        },
    )
    assert bad_c.status_code == 422

    # 7. Full consent succeeds
    ok_c = client.post(
        "/api/v1/voice-research/consent",
        headers=h_tok1,
        json={
            "age_18_plus": True,
            "voluntary": True,
            "usage_understood": True,
            "external_ai_disclosure": True,
            "fictional_data_only": True,
            "withdrawal_understood": True,
        },
    )
    assert ok_c.status_code == 200

    # 8. Valid upload + idempotent replay
    up1 = client.post(
        "/api/v1/voice-research/recordings",
        headers=h_tok1,
        data={"assignment_id": aid, "idempotency_key": "k-1"},
        files={"audio_file": ("spk01.wav", _dummy_wav(), "audio/wav")},
    )
    assert up1.status_code == 201, up1.text
    up_replay = client.post(
        "/api/v1/voice-research/recordings",
        headers=h_tok1,
        data={"assignment_id": aid, "idempotency_key": "k-1"},
        files={"audio_file": ("spk01.wav", _dummy_wav(), "audio/wav")},
    )
    assert up_replay.status_code == 201
    assert up_replay.json()["idempotent_replay"] is True

    # 9. Admin overview reflects 1 valid recording & 0 evaluated
    ov = client.get("/api/v1/admin/voice-research/overview", headers=h_admin)
    assert ov.status_code == 200
    assert ov.json()["collected_recordings"] == 1
    assert ov.json()["eligible_recordings"] == 1
    assert ov.json()["human_evaluation_status"] == "pending_live_stt_execution"

    # 10. Withdrawal deletes audio and revokes invitation token
    wd = client.post("/api/v1/voice-research/withdraw", headers=h_tok1, json={})
    assert wd.status_code == 200
    assert wd.json()["audio_objects_deleted"] == 1
    assert (
        client.post("/api/v1/voice-research/session", json={"invitation_token": tok1}).status_code
        == 422
    )

    # 11. Admin evaluate delegates to existing evaluator and stays pending when 0 real files
    ev = client.post("/api/v1/admin/voice-research/evaluate", headers=h_admin)
    assert ev.status_code == 200
    assert ev.json()["cohort"]["status"] == "pending_consenting_speakers"
