"""PostgreSQL-backed repository for Phase 7.2 Voice Research Portal (migration 0010)."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import tempfile
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Protocol

from app.core.config import Settings
from app.core.exceptions import (
    DomainValidationError,
    NotFoundDomainError,
)
from app.core.security import AuthPrincipal
from app.db import least_privilege_rls_transaction, pooled_tls_connection
from app.modules.evaluation_harness.human_prompts import load_canonical_human_prompts
from app.modules.vaani_engine.audio import validate_audio_upload


class VoiceAudioStorage(Protocol):
    """Abstract private object storage for volunteer voice recordings."""

    def put_object(self, path: str, content: bytes, mime_type: str) -> None: ...
    def get_object(self, path: str) -> bytes: ...
    def delete_object(self, path: str) -> bool: ...
    def exists(self, path: str) -> bool: ...


class InMemoryVoiceAudioStorage:
    """Explicitly labeled in-memory test storage adapter (NOT hosted Supabase Storage)."""

    def __init__(self) -> None:
        self._objects: dict[str, bytes] = {}

    def put_object(self, path: str, content: bytes, mime_type: str) -> None:
        _ = mime_type
        self._objects[path] = bytes(content)

    def get_object(self, path: str) -> bytes:
        if path not in self._objects:
            raise FileNotFoundError(f"Audio object not found: {path}")
        return self._objects[path]

    def delete_object(self, path: str) -> bool:
        return self._objects.pop(path, None) is not None

    def exists(self, path: str) -> bool:
        return path in self._objects

    @property
    def object_count(self) -> int:
        return len(self._objects)


class SupabaseVoiceAudioStorage:
    """Private Supabase Storage adapter for volunteer voice recordings.

    Uses server-side service credentials strictly inside the backend; never exposes
    credentials or signed URLs to callers.
    """

    def __init__(self, settings: Settings, bucket: str = "msme-documents") -> None:
        self._settings = settings
        self._bucket = bucket

    def _headers(self) -> dict[str, str]:
        key = (self._settings.supabase_secret_key or "").strip()
        if not key or not (self._settings.supabase_url or "").strip():
            raise RuntimeError(
                "SupabaseVoiceAudioStorage requires SUPABASE_URL and SUPABASE_SECRET_KEY."
            )
        return {"Authorization": f"Bearer {key}", "apikey": key}

    def _object_url(self, path: str) -> str:
        base = self._settings.supabase_url.rstrip("/")
        clean = path.lstrip("/")
        return f"{base}/storage/v1/object/{self._bucket}/{clean}"

    def put_object(self, path: str, content: bytes, mime_type: str) -> None:
        import httpx

        headers = {**self._headers(), "Content-Type": mime_type, "x-upsert": "false"}
        resp = httpx.post(self._object_url(path), headers=headers, content=content, timeout=30.0)
        resp.raise_for_status()

    def get_object(self, path: str) -> bytes:
        import httpx

        resp = httpx.get(self._object_url(path), headers=self._headers(), timeout=30.0)
        if resp.status_code == 404:
            raise FileNotFoundError(f"Audio object not found: {path}")
        resp.raise_for_status()
        return resp.content

    def delete_object(self, path: str) -> bool:
        import httpx

        resp = httpx.delete(self._object_url(path), headers=self._headers(), timeout=30.0)
        if resp.status_code == 404:
            return False
        resp.raise_for_status()
        return True

    def exists(self, path: str) -> bool:
        import httpx

        resp = httpx.head(self._object_url(path), headers=self._headers(), timeout=15.0)
        return resp.status_code == 200


class PostgresVoiceResearchRepository:
    """Fail-closed least-privilege repository for public.voice_research_* tables."""

    def __init__(
        self,
        settings: Settings,
        *,
        storage: VoiceAudioStorage | None = None,
    ) -> None:
        self._settings = settings
        self._storage: VoiceAudioStorage = storage or InMemoryVoiceAudioStorage()

    @property
    def storage(self) -> VoiceAudioStorage:
        return self._storage

    def create_invitation(
        self,
        req: Any,
        *,
        admin_principal: AuthPrincipal,
    ) -> dict[str, Any]:
        """Create participant, canonical prompt assignments, and SHA-256-hashed invitation."""
        manifest = load_canonical_human_prompts()
        for lang in req.language_codes:
            if lang not in {"en-IN", "hi-IN", "kn-IN"}:
                raise DomainValidationError(f"Unsupported language_code '{lang}'.")
        for uid in req.utterance_ids:
            if uid not in manifest.by_id:
                raise DomainValidationError(f"Unsupported canonical utterance_id '{uid}'.")
            if manifest.by_id[uid].split != req.split:
                raise DomainValidationError(
                    f"Prompt '{uid}' belongs to canonical split '{manifest.by_id[uid].split}', "
                    f"not '{req.split}'."
                )

        raw_token = secrets.token_urlsafe(32)
        tok_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        inv_id = str(uuid.uuid4())
        expires_at = datetime.now(UTC) + timedelta(hours=req.expires_in_hours)

        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with least_privilege_rls_transaction(
                conn,
                user_id=admin_principal.user_id,
                role_claim="authenticated",
                app_role=admin_principal.role.value,
            ) as cur:
                cur.execute(
                    "SELECT id::text, split FROM public.voice_research_participants "
                    "WHERE speaker_label = %s",
                    (req.speaker_label,),
                )
                row = cur.fetchone()
                if row:
                    pid, existing_split = str(row["id"]), str(row["split"])
                    if existing_split != req.split:
                        raise DomainValidationError(
                            f"Speaker '{req.speaker_label}' is already assigned to "
                            f"'{existing_split}'."
                        )
                else:
                    pid = str(uuid.uuid4())
                    cur.execute(
                        """
                        INSERT INTO public.voice_research_participants
                            (id, speaker_label, split, language_codes, status, created_by)
                        VALUES (%s, %s, %s, %s::jsonb, 'active', %s)
                        """,
                        (
                            pid,
                            req.speaker_label,
                            req.split,
                            json.dumps(sorted(set(req.language_codes))),
                            admin_principal.user_id,
                        ),
                    )

                for uid in req.utterance_ids:
                    p = manifest.by_id[uid]
                    cur.execute(
                        """
                        INSERT INTO public.voice_research_assignments
                            (id, participant_id, utterance_id, split, language_code,
                             acoustic_condition, status)
                        VALUES (%s, %s, %s, %s, %s, %s, 'pending')
                        ON CONFLICT (participant_id, utterance_id) DO NOTHING
                        """,
                        (
                            str(uuid.uuid4()),
                            pid,
                            uid,
                            p.split,
                            p.language_code,
                            p.acoustic_condition,
                        ),
                    )

                cur.execute(
                    """
                    INSERT INTO public.voice_research_invitations
                        (id, participant_id, token_hash, expires_at, created_by)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (inv_id, pid, tok_hash, expires_at, admin_principal.user_id),
                )

                cur.execute(
                    "SELECT COUNT(*)::int AS cnt FROM public.voice_research_assignments "
                    "WHERE participant_id = %s",
                    (pid,),
                )
                cnt = int(cur.fetchone()["cnt"])

        return {
            "invitation_id": inv_id,
            "participant_id": pid,
            "speaker_label": req.speaker_label,
            "split": req.split,
            "expires_at": expires_at.isoformat(),
            "assigned_count": cnt,
            "invitation_token": raw_token,
        }

    def resolve_invitation(
        self, raw_token: str, *, principal: AuthPrincipal
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        if not raw_token or len(raw_token) < 16:
            raise DomainValidationError("Invalid invitation token.", code="invalid_invitation")
        tok_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with least_privilege_rls_transaction(
                conn,
                user_id=principal.user_id,
                role_claim="authenticated",
                app_role=principal.role.value,
            ) as cur:
                cur.execute(
                    """
                    SELECT i.id::text AS invitation_id, i.participant_id::text AS participant_id,
                           i.token_hash, i.expires_at, i.revoked_at,
                           p.speaker_label, p.split, p.language_codes, p.status AS p_status
                    FROM public.voice_research_invitations i
                    JOIN public.voice_research_participants p ON p.id = i.participant_id
                    WHERE i.token_hash = %s
                    """,
                    (tok_hash,),
                )
                row = cur.fetchone()
        if not row or not hmac.compare_digest(str(row["token_hash"]), tok_hash):
            raise DomainValidationError("Invalid invitation token.", code="invalid_invitation")
        if row["revoked_at"] is not None:
            raise DomainValidationError("Invitation has been revoked.", code="invitation_revoked")
        exp = row["expires_at"]
        if isinstance(exp, datetime) and exp <= datetime.now(UTC):
            raise DomainValidationError("Invitation has expired.", code="invitation_expired")
        if str(row["p_status"]) == "withdrawn":
            raise DomainValidationError("Participant has withdrawn.", code="participant_withdrawn")
        return (
            {
                "invitation_id": str(row["invitation_id"]),
                "participant_id": str(row["participant_id"]),
                "token_hash": str(row["token_hash"]),
            },
            {
                "participant_id": str(row["participant_id"]),
                "speaker_label": str(row["speaker_label"]),
                "split": str(row["split"]),
                "language_codes": list(row["language_codes"] or []),
                "status": str(row["p_status"]),
            },
        )

    def get_volunteer_session(
        self, raw_token: str, *, principal: AuthPrincipal
    ) -> dict[str, Any]:
        _, participant = self.resolve_invitation(raw_token, principal=principal)
        pid = participant["participant_id"]
        manifest = load_canonical_human_prompts()
        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with least_privilege_rls_transaction(
                conn,
                user_id=principal.user_id,
                role_claim="authenticated",
                app_role=principal.role.value,
            ) as cur:
                cur.execute(
                    "SELECT id::text FROM public.voice_research_consents "
                    "WHERE participant_id = %s LIMIT 1",
                    (pid,),
                )
                has_consent = cur.fetchone() is not None
                cur.execute(
                    """
                    SELECT id::text AS assignment_id, utterance_id, status
                    FROM public.voice_research_assignments
                    WHERE participant_id = %s
                    ORDER BY utterance_id
                    """,
                    (pid,),
                )
                a_rows = cur.fetchall()

        assigned = []
        for a in a_rows:
            p = manifest.by_id[str(a["utterance_id"])]
            assigned.append(
                {
                    "assignment_id": str(a["assignment_id"]),
                    "status": str(a["status"]),
                    **p.volunteer_view(),
                }
            )
        return {
            "speaker_label": participant["speaker_label"],
            "language_codes": participant["language_codes"],
            "consent_completed": has_consent,
            "participant_status": participant["status"],
            "total_assigned": len(assigned),
            "submitted_count": sum(1 for a in assigned if a["status"] == "submitted"),
            "estimated_minutes": max(1, round(len(assigned) * 0.5)),
            "assignments": assigned,
        }

    def record_consent(
        self, raw_token: str, consent: Any, *, principal: AuthPrincipal
    ) -> dict[str, Any]:
        _, participant = self.resolve_invitation(raw_token, principal=principal)
        if not all(
            (
                consent.age_18_plus,
                consent.voluntary,
                consent.usage_understood,
                consent.external_ai_disclosure,
                consent.fictional_data_only,
                consent.withdrawal_understood,
            )
        ):
            raise DomainValidationError(
                "All six independent consent confirmations are required.",
                code="consent_incomplete",
            )
        cid = str(uuid.uuid4())
        now_dt = datetime.now(UTC)
        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with least_privilege_rls_transaction(
                conn,
                user_id=principal.user_id,
                role_claim="authenticated",
                app_role=principal.role.value,
            ) as cur:
                cur.execute(
                    """
                    INSERT INTO public.voice_research_consents
                        (id, participant_id, age_18_plus, voluntary, usage_understood,
                         external_ai_disclosure, fictional_data_only, withdrawal_understood,
                         policy_version, recorded_at)
                    VALUES (%s, %s, true, true, true, true, true, true, 'phase7.2-v1', %s)
                    """,
                    (cid, participant["participant_id"], now_dt),
                )
        return {
            "consent_id": cid,
            "consent_completed": True,
            "speaker_label": participant["speaker_label"],
            "recorded_at": now_dt.isoformat(),
        }

    def submit_recording(
        self,
        *,
        raw_token: str,
        assignment_id: str,
        idempotency_key: str,
        filename: str,
        mime_type: str,
        content: bytes,
        principal: AuthPrincipal,
    ) -> dict[str, Any]:
        _, participant = self.resolve_invitation(raw_token, principal=principal)
        pid = participant["participant_id"]
        info = validate_audio_upload(
            filename=filename,
            mime_type=mime_type,
            content=content,
            settings=self._settings,
        )
        sha = hashlib.sha256(content).hexdigest()
        rec_id = str(uuid.uuid4())

        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with least_privilege_rls_transaction(
                conn,
                user_id=principal.user_id,
                role_claim="authenticated",
                app_role=principal.role.value,
            ) as cur:
                cur.execute(
                    "SELECT id::text FROM public.voice_research_consents "
                    "WHERE participant_id = %s LIMIT 1",
                    (pid,),
                )
                if cur.fetchone() is None:
                    raise DomainValidationError(
                        "Explicit consent must be completed before uploading audio.",
                        code="consent_required",
                    )
                cur.execute(
                    "SELECT utterance_id FROM public.voice_research_assignments "
                    "WHERE id = %s AND participant_id = %s",
                    (assignment_id, pid),
                )
                a_row = cur.fetchone()
                if a_row is None:
                    raise NotFoundDomainError("Prompt assignment not found.")
                utterance_id = str(a_row["utterance_id"])

                cur.execute(
                    "SELECT id::text FROM public.voice_research_recordings "
                    "WHERE assignment_id = %s AND idempotency_key = %s",
                    (assignment_id, idempotency_key.strip()),
                )
                dup = cur.fetchone()
                if dup:
                    return {
                        "recording_id": str(dup["id"]),
                        "assignment_id": assignment_id,
                        "status": "submitted",
                        "idempotent_replay": True,
                    }

                storage_path = (
                    f"voice-research/{participant['speaker_label']}/{utterance_id}/{rec_id}"
                )
                self._storage.put_object(storage_path, content, mime_type)
                try:
                    cur.execute(
                        """
                        INSERT INTO public.voice_research_recordings
                            (id, assignment_id, participant_id, idempotency_key,
                             storage_bucket, storage_path, mime_type, byte_size,
                             sha256, duration_seconds, sample_rate_hz, channels,
                             rms_energy, validation_status)
                        VALUES (%s, %s, %s, %s, 'msme-documents', %s, %s, %s,
                                %s, %s, %s, %s, %s, 'valid')
                        """,
                        (
                            rec_id,
                            assignment_id,
                            pid,
                            idempotency_key.strip(),
                            storage_path,
                            mime_type,
                            len(content),
                            sha,
                            info.duration_seconds,
                            info.sample_rate_hz,
                            info.channels,
                            info.rms_energy,
                        ),
                    )
                    cur.execute(
                        "UPDATE public.voice_research_assignments SET status = 'submitted' "
                        "WHERE id = %s",
                        (assignment_id,),
                    )
                    cur.execute(
                        "SELECT COUNT(*) FILTER (WHERE status != 'submitted')::int AS rem "
                        "FROM public.voice_research_assignments WHERE participant_id = %s",
                        (pid,),
                    )
                    if int(cur.fetchone()["rem"]) == 0:
                        cur.execute(
                            "UPDATE public.voice_research_participants "
                            "SET status = 'completed' WHERE id = %s",
                            (pid,),
                        )
                except Exception:
                    self._storage.delete_object(storage_path)
                    raise

        return {
            "recording_id": rec_id,
            "assignment_id": assignment_id,
            "utterance_id": utterance_id,
            "storage_path": storage_path,
            "duration_seconds": info.duration_seconds,
            "status": "submitted",
            "idempotent_replay": False,
        }

    def get_eligible_recordings(self, *, admin_principal: AuthPrincipal) -> list[dict[str, Any]]:
        """Shared eligibility loader for both preview and evaluation execution."""
        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with least_privilege_rls_transaction(
                conn,
                user_id=admin_principal.user_id,
                role_claim="authenticated",
                app_role=admin_principal.role.value,
            ) as cur:
                cur.execute(
                    """
                    SELECT r.id::text AS recording_id,
                           r.storage_path,
                           r.mime_type,
                           r.sha256,
                           a.utterance_id,
                           a.split,
                           a.language_code,
                           a.acoustic_condition,
                           p.speaker_label,
                           p.id::text AS participant_id
                    FROM public.voice_research_recordings r
                    JOIN public.voice_research_assignments a ON a.id = r.assignment_id
                    JOIN public.voice_research_participants p ON p.id = r.participant_id
                    WHERE r.deleted_at IS NULL
                      AND r.validation_status = 'valid'
                      AND p.status != 'withdrawn'
                      AND EXISTS (
                          SELECT 1 FROM public.voice_research_consents c
                          WHERE c.participant_id = p.id
                      )
                    ORDER BY p.speaker_label, a.utterance_id
                    """
                )
                return [dict(row) for row in cur.fetchall()]

    def evaluation_preview(self, *, admin_principal: AuthPrincipal) -> dict[str, Any]:
        eligible = self.get_eligible_recordings(admin_principal=admin_principal)
        return {
            "eligible_recordings": len(eligible),
            "ready_for_evaluation": len(eligible) > 0,
            "status": (
                "ready_for_admin_evaluation" if eligible else "pending_consenting_speakers"
            ),
        }

    def run_evaluation_from_storage(
        self,
        *,
        admin_principal: AuthPrincipal,
        eligible_rows: list[dict[str, Any]],
        evaluator_fn: Any,
        live: bool,
    ) -> dict[str, Any]:
        """Materialize eligible audio to secure tempdir, evaluate, clean up, and persist."""
        manifest = load_canonical_human_prompts()
        with tempfile.TemporaryDirectory(prefix="regready_eval_") as tmp:
            tmp_dir = Path(tmp)
            utterances: list[dict[str, Any]] = []
            for row in eligible_rows:
                raw_bytes = self._storage.get_object(str(row["storage_path"]))
                if hashlib.sha256(raw_bytes).hexdigest() != str(row["sha256"]):
                    continue
                ext = "m4a" if "mp4" in str(row["mime_type"]) else "wav"
                fp = tmp_dir / f"{row['recording_id']}.{ext}"
                fp.write_bytes(raw_bytes)
                spec = manifest.by_id[str(row["utterance_id"])]
                utterances.append(
                    {
                        "utterance_id": spec.utterance_id,
                        "speaker_label": str(row["speaker_label"]),
                        "split": str(row["split"]),
                        "language_code": str(row["language_code"]),
                        "audio_origin": "human_recorded",
                        "audio_file": str(fp),
                        "audio_sha256": str(row["sha256"]),
                        "reference_transcript": spec.reference_transcript,
                        "expected_facts": spec.expected_facts,
                        "expected_ambiguous": spec.expected_ambiguous,
                        "categories": spec.categories,
                    }
                )
            return evaluator_fn(utterances, manifest, live)

    def withdraw_participant(
        self,
        *,
        principal: AuthPrincipal,
        speaker_label: str,
        initiated_by: str,
        reason_code: str = "participant_requested",
    ) -> dict[str, Any]:
        """Atomically mark participant withdrawn, delete audio objects, and revoke tokens."""
        wid = str(uuid.uuid4())
        now_dt = datetime.now(UTC)
        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with least_privilege_rls_transaction(
                conn,
                user_id=principal.user_id,
                role_claim="authenticated",
                app_role=principal.role.value,
            ) as cur:
                cur.execute(
                    "SELECT id::text FROM public.voice_research_participants "
                    "WHERE speaker_label = %s",
                    (speaker_label,),
                )
                row = cur.fetchone()
                if not row:
                    raise NotFoundDomainError("Research participant not found.")
                pid = str(row["id"])

                cur.execute(
                    "SELECT storage_path FROM public.voice_research_recordings "
                    "WHERE participant_id = %s AND deleted_at IS NULL",
                    (pid,),
                )
                paths = [str(r["storage_path"]) for r in cur.fetchall()]
                deleted_blobs = sum(1 for p in paths if self._storage.delete_object(p))

                cur.execute(
                    "UPDATE public.voice_research_participants "
                    "SET status = 'withdrawn', withdrawn_at = %s WHERE id = %s",
                    (now_dt, pid),
                )
                cur.execute(
                    "UPDATE public.voice_research_invitations "
                    "SET revoked_at = %s WHERE participant_id = %s AND revoked_at IS NULL",
                    (now_dt, pid),
                )
                cur.execute(
                    "UPDATE public.voice_research_assignments "
                    "SET status = 'withdrawn' WHERE participant_id = %s",
                    (pid,),
                )
                cur.execute(
                    "UPDATE public.voice_research_recordings "
                    "SET deleted_at = %s WHERE participant_id = %s AND deleted_at IS NULL",
                    (now_dt, pid),
                )
                cur.execute(
                    """
                    INSERT INTO public.voice_research_withdrawals
                        (id, participant_id, reason_code, initiated_by, audio_objects_deleted)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (wid, pid, reason_code, initiated_by, deleted_blobs),
                )
        return {
            "withdrawal_id": wid,
            "participant_id": pid,
            "speaker_label": speaker_label,
            "initiated_by": initiated_by,
            "audio_objects_deleted": deleted_blobs,
            "recorded_at": now_dt.isoformat(),
        }
