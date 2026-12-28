"""PostgreSQL-backed repository for Phase 7.2 Voice Research Portal (migration 0010)."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from app.core.config import Settings
from app.core.security import AuthPrincipal
from app.repositories.postgres_repo import least_privilege_rls_transaction


class PostgresVoiceResearchRepository:
    """Fail-closed least-privilege repository for public.voice_research_* tables."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def persist_participant_and_invitation(
        self,
        *,
        principal: AuthPrincipal,
        participant: dict[str, Any],
        invitation: dict[str, Any],
        assignments: list[dict[str, Any]],
    ) -> None:
        """Persist participant, hashed invitation, and prompt assignments transactionally."""
        with least_privilege_rls_transaction(self._settings, principal) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO public.voice_research_participants
                        (id, speaker_label, split, language_codes, status, created_by)
                    VALUES (%s, %s, %s, %s::jsonb, %s, %s)
                    ON CONFLICT (speaker_label) DO UPDATE
                        SET language_codes = EXCLUDED.language_codes
                    """,
                    (
                        participant["participant_id"],
                        participant["speaker_label"],
                        participant["split"],
                        json.dumps(participant["language_codes"]),
                        participant["status"],
                        principal.user_id,
                    ),
                )
                for a in assignments:
                    cur.execute(
                        """
                        INSERT INTO public.voice_research_assignments
                            (id, participant_id, utterance_id, split, language_code,
                             acoustic_condition, status)
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (participant_id, utterance_id) DO NOTHING
                        """,
                        (
                            a["assignment_id"],
                            a["participant_id"],
                            a["utterance_id"],
                            a["split"],
                            a["language_code"],
                            a["acoustic_condition"],
                            a["status"],
                        ),
                    )
                cur.execute(
                    """
                    INSERT INTO public.voice_research_invitations
                        (id, participant_id, token_hash, expires_at, created_by)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (
                        invitation["invitation_id"],
                        invitation["participant_id"],
                        invitation["token_hash"],
                        invitation["expires_at"],
                        principal.user_id,
                    ),
                )

    def record_withdrawal(
        self,
        *,
        principal: AuthPrincipal,
        participant_id: str,
        initiated_by: str,
        reason_code: str,
        audio_objects_deleted: int,
    ) -> dict[str, Any]:
        """Atomically mark participant withdrawn, revoke invitations, and log deletion event."""
        wid = str(uuid.uuid4())
        now_iso = datetime.now(UTC).isoformat()
        with least_privilege_rls_transaction(self._settings, principal) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE public.voice_research_participants
                    SET status = 'withdrawn', withdrawn_at = timezone('utc', now())
                    WHERE id = %s
                    """,
                    (participant_id,),
                )
                cur.execute(
                    """
                    UPDATE public.voice_research_invitations
                    SET revoked_at = timezone('utc', now())
                    WHERE participant_id = %s AND revoked_at IS NULL
                    """,
                    (participant_id,),
                )
                cur.execute(
                    """
                    UPDATE public.voice_research_assignments
                    SET status = 'withdrawn'
                    WHERE participant_id = %s
                    """,
                    (participant_id,),
                )
                cur.execute(
                    """
                    UPDATE public.voice_research_recordings
                    SET deleted_at = timezone('utc', now())
                    WHERE participant_id = %s AND deleted_at IS NULL
                    """,
                    (participant_id,),
                )
                cur.execute(
                    """
                    INSERT INTO public.voice_research_withdrawals
                        (id, participant_id, reason_code, initiated_by, audio_objects_deleted)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (wid, participant_id, reason_code, initiated_by, audio_objects_deleted),
                )
        return {
            "withdrawal_id": wid,
            "participant_id": participant_id,
            "initiated_by": initiated_by,
            "audio_objects_deleted": audio_objects_deleted,
            "recorded_at": now_iso,
        }
