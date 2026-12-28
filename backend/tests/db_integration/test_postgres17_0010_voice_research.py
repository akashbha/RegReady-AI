"""Isolated PostgreSQL 17 end-to-end acceptance test for Phase 7.2.1 (migration 0010)."""

from __future__ import annotations

import hashlib
import io
import math
import os
import struct
import uuid
import wave

import psycopg
import pytest

from app.core.config import Settings
from app.core.security import AuthPrincipal, UserRole
from app.modules.voice_research import CreateInvitationRequest
from app.modules.voice_research.postgres_repo import (
    InMemoryVoiceAudioStorage,
    PostgresVoiceResearchRepository,
)


def _dummy_wav(duration_sec: float = 0.8) -> bytes:
    sr = 16000
    n = int(sr * duration_sec)
    frames = b"".join(
        struct.pack("<h", int(12000 * math.sin(2.0 * math.pi * 300.0 * (i / sr))))
        for i in range(n)
    )
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(frames)
    return buf.getvalue()


def _connect(env_var: str) -> psycopg.Connection[tuple[object, ...]]:
    dsn = os.environ[env_var]
    ca = os.environ.get("SUPABASE_PG_SSLROOTCERT")
    kwargs: dict[str, str] = {}
    if ca:
        kwargs["sslrootcert"] = ca
    return psycopg.connect(dsn, **kwargs)


def test_migration_0010_voice_research_tables_rls_and_withdrawal_pg17() -> None:
    """Verify 0010 tables, RLS, token_hash check, restart persistence, eval, and withdrawal."""
    # 1. Verify tables & RLS exist on fresh PG17
    with _connect("TEST_PG17_FRESH_URL") as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT tablename, rowsecurity
                FROM pg_tables
                WHERE schemaname = 'public'
                  AND tablename LIKE 'voice_research_%'
                ORDER BY tablename
                """
            )
            rows = cur.fetchall()
            expected = {
                "voice_research_assignments",
                "voice_research_consents",
                "voice_research_invitations",
                "voice_research_participants",
                "voice_research_recordings",
                "voice_research_withdrawals",
            }
            assert {str(r[0]) for r in rows} == expected
            assert all(bool(r[1]) for r in rows)

            # Seed an admin auth user + profile for FK integrity
            admin_id = str(uuid.uuid4())
            cur.execute(
                "INSERT INTO auth.users (id, email) VALUES (%s, %s)",
                (admin_id, f"vr-admin-{admin_id[:8]}@example.test"),
            )
            cur.execute(
                """
                INSERT INTO public.user_profiles (id, role, display_name, preferred_language)
                VALUES (%s, 'admin', %s, 'en-IN')
                """,
                (admin_id, f"VR Admin {admin_id[:8]}"),
            )

            # Verify token_hash CHECK constraint rejects non-64-hex raw tokens
            pid = str(uuid.uuid4())
            cur.execute(
                """
                INSERT INTO public.voice_research_participants
                    (id, speaker_label, split, language_codes, status, created_by)
                VALUES (%s, %s, 'dev', '["en-IN"]'::jsonb, 'active', %s)
                """,
                (pid, f"SPK-T{pid[:6]}", admin_id),
            )
            with pytest.raises(psycopg.errors.CheckViolation):
                with conn.transaction():
                    cur.execute(
                        """
                        INSERT INTO public.voice_research_invitations
                            (participant_id, token_hash, expires_at)
                        VALUES (%s, 'not-a-sha256-hash', timezone('utc', now()) + interval '1 day')
                        """,
                        (pid,),
                    )
        conn.commit()

    # 2. Full persistent lifecycle via PostgresVoiceResearchRepository + test storage adapter
    settings = Settings(
        _env_file=None,
        app_env="test",
        dev_repository_mode="disabled",
        synthetic_fixtures_enabled=True,
        organizer_journey_confirmed=False,
        allow_synthetic_rules=True,
        supabase_url="https://example.supabase.co",
        supabase_publishable_key="test-pub",
        supabase_secret_key="test-sec",  # noqa: S106
        database_url=os.environ["TEST_PG17_FRESH_URL"],
        app_database_url=os.environ["TEST_PG17_FRESH_APP_URL"],
        llm_provider="none",
        sarvam_api_key="",
    )
    admin_p = AuthPrincipal(user_id=admin_id, role=UserRole.ADMIN)
    shared_storage = InMemoryVoiceAudioStorage()  # Explicit test storage adapter

    repo1 = PostgresVoiceResearchRepository(settings, storage=shared_storage)
    spk_label = f"SPK-I{uuid.uuid4().hex[:6].upper()}"
    inv = repo1.create_invitation(
        CreateInvitationRequest(
            speaker_label=spk_label,
            split="dev",
            language_codes=["en-IN"],
            utterance_ids=["VB-EN-01"],
            expires_in_hours=24,
        ),
        admin_principal=admin_p,
    )
    raw_token = inv["invitation_token"]

    sess1 = repo1.get_volunteer_session(raw_token, principal=admin_p)
    assert sess1["speaker_label"] == spk_label
    assert sess1["consent_completed"] is False
    aid = sess1["assignments"][0]["assignment_id"]

    class _Consent:
        age_18_plus = True
        voluntary = True
        usage_understood = True
        external_ai_disclosure = True
        fictional_data_only = True
        withdrawal_understood = True

    repo1.record_consent(raw_token, _Consent(), principal=admin_p)
    up = repo1.submit_recording(
        raw_token=raw_token,
        assignment_id=aid,
        idempotency_key="pg17-k1",
        filename=f"{spk_label}_VB-EN-01.wav",
        mime_type="audio/wav",
        content=_dummy_wav(),
        principal=admin_p,
    )
    assert up["status"] == "submitted"
    assert shared_storage.object_count == 1
    assert shared_storage.exists(up["storage_path"])

    # 3. Destroy and recreate repository instance -> progress survives restart
    del repo1
    repo2 = PostgresVoiceResearchRepository(settings, storage=shared_storage)
    sess2 = repo2.get_volunteer_session(raw_token, principal=admin_p)
    assert sess2["submitted_count"] == 1
    assert sess2["consent_completed"] is True

    # 4. Evaluation preview & actual evaluation execution receive 1 eligible sample
    preview = repo2.evaluation_preview(admin_principal=admin_p)
    assert preview["eligible_recordings"] == 1
    eligible = repo2.get_eligible_recordings(admin_principal=admin_p)
    assert len(eligible) == 1

    received_counts: list[int] = []

    def _mock_eval(utterances: list[dict[str, object]], _m: object, _live: bool) -> dict[str, int]:
        received_counts.append(len(utterances))
        for u in utterances:
            fp = str(u["audio_file"])
            assert hashlib.sha256(open(fp, "rb").read()).hexdigest() == str(u["audio_sha256"])
        return {"evaluated": len(utterances)}

    ev_res = repo2.run_evaluation_from_storage(
        admin_principal=admin_p,
        eligible_rows=eligible,
        evaluator_fn=_mock_eval,
        live=True,
    )
    assert received_counts == [1]
    assert ev_res["evaluated"] == 1

    # 5. Withdraw participant -> storage object deleted (1 -> 0), excluded, token revoked
    wd = repo2.withdraw_participant(
        principal=admin_p, speaker_label=spk_label, initiated_by="participant"
    )
    assert wd["audio_objects_deleted"] == 1
    assert shared_storage.object_count == 0
    assert repo2.evaluation_preview(admin_principal=admin_p)["eligible_recordings"] == 0
    with pytest.raises(Exception):  # noqa: B017
        repo2.get_volunteer_session(raw_token, principal=admin_p)
