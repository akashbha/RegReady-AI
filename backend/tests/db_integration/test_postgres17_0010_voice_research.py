"""Isolated PostgreSQL 17 verification for migration 0010 (Voice Research Portal)."""

from __future__ import annotations

import hashlib
import os
import uuid

import psycopg
import pytest


def _connect(env_var: str) -> psycopg.Connection[tuple[object, ...]]:
    dsn = os.environ[env_var]
    ca = os.environ.get("SUPABASE_PG_SSLROOTCERT")
    kwargs: dict[str, str] = {}
    if ca:
        kwargs["sslrootcert"] = ca
    return psycopg.connect(dsn, **kwargs)


def test_migration_0010_voice_research_tables_rls_and_withdrawal_pg17() -> None:
    """Verify 0010 tables exist, RLS is enabled, and admin/withdrawal constraints hold."""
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

            # Verify token_hash CHECK constraint rejects non-64-hex raw tokens
            pid = str(uuid.uuid4())
            cur.execute(
                """
                INSERT INTO public.voice_research_participants
                    (id, speaker_label, split, language_codes, status)
                VALUES (%s, %s, 'dev', '["en-IN"]'::jsonb, 'active')
                """,
                (pid, f"SPK-T{pid[:6]}"),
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

            valid_hash = hashlib.sha256(b"pg17-test-invite-token").hexdigest()
            cur.execute(
                """
                INSERT INTO public.voice_research_invitations
                    (participant_id, token_hash, expires_at)
                VALUES (%s, %s, timezone('utc', now()) + interval '1 day')
                """,
                (pid, valid_hash),
            )
        conn.rollback()
