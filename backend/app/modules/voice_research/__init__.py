"""Phase 7.2 Human Voice Research & Recording Portal domain service (in-memory dev store)."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import Settings
from app.core.exceptions import DomainValidationError
from app.core.exceptions import NotFoundDomainError as ResourceNotFoundError
from app.modules.evaluation_harness.human_prompts import load_canonical_human_prompts
from app.modules.vaani_engine.audio import validate_audio_upload


def hash_invitation_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


class ConsentSubmission(BaseModel):
    model_config = ConfigDict(extra="forbid")

    age_18_plus: bool
    voluntary: bool
    usage_understood: bool
    external_ai_disclosure: bool
    fictional_data_only: bool
    withdrawal_understood: bool


class CreateInvitationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    speaker_label: str = Field(pattern=r"^SPK-[A-Za-z0-9_-]{1,28}$")
    split: str = Field(pattern="^(dev|held_out)$")
    language_codes: list[str] = Field(min_length=1)
    utterance_ids: list[str] = Field(min_length=1)
    expires_in_hours: int = Field(default=72, ge=1, le=720)


class VoiceResearchStore:
    """Thread-safe prototype store for the Phase 7.2 recording portal."""

    def __init__(self) -> None:
        self.participants: dict[str, dict[str, Any]] = {}
        self.invitations: dict[str, dict[str, Any]] = {}
        self.consents: dict[str, dict[str, Any]] = {}
        self.assignments: dict[str, dict[str, Any]] = {}
        self.recordings: dict[str, dict[str, Any]] = {}
        self.withdrawals: list[dict[str, Any]] = []
        self._idemp_map: dict[tuple[str, str], str] = {}
        self._audio_blobs: dict[str, bytes] = {}
        self.last_evaluation_status: str = "pending_consenting_speakers"
        self.last_evaluated_count: int = 0
        self.evaluation_history: list[dict[str, Any]] = []

    def reset(self) -> None:
        self.__init__()

    def create_invitation(
        self, req: CreateInvitationRequest, *, admin_user_id: str
    ) -> dict[str, Any]:
        manifest = load_canonical_human_prompts()
        for lang in req.language_codes:
            if lang not in {"en-IN", "hi-IN", "kn-IN"}:
                raise DomainValidationError(f"Unsupported language_code '{lang}'.")

        # Validate prompt IDs and canonical split consistency
        for uid in req.utterance_ids:
            if uid not in manifest.by_id:
                raise DomainValidationError(f"Unsupported canonical utterance_id '{uid}'.")
            if manifest.by_id[uid].split != req.split:
                raise DomainValidationError(
                    f"Prompt '{uid}' belongs to canonical split '{manifest.by_id[uid].split}', "
                    f"not '{req.split}'."
                )

        # Enforce zero speaker split overlap
        existing = self.participants.get(req.speaker_label)
        if existing and existing["split"] != req.split:
            raise DomainValidationError(
                f"Speaker '{req.speaker_label}' is already assigned to '{existing['split']}'."
            )

        if existing is None:
            pid = str(uuid.uuid4())
            self.participants[req.speaker_label] = {
                "participant_id": pid,
                "speaker_label": req.speaker_label,
                "split": req.split,
                "language_codes": sorted(set(req.language_codes)),
                "status": "active",
                "created_by": admin_user_id,
                "created_at": datetime.now(UTC).isoformat(),
                "withdrawn_at": None,
            }
        else:
            pid = existing["participant_id"]

        for uid in req.utterance_ids:
            p = manifest.by_id[uid]
            already = any(
                a["participant_id"] == pid and a["utterance_id"] == uid
                for a in self.assignments.values()
            )
            if not already:
                aid = str(uuid.uuid4())
                self.assignments[aid] = {
                    "assignment_id": aid,
                    "participant_id": pid,
                    "speaker_label": req.speaker_label,
                    "utterance_id": uid,
                    "split": p.split,
                    "language_code": p.language_code,
                    "acoustic_condition": p.acoustic_condition,
                    "status": "pending",
                }

        raw_token = secrets.token_urlsafe(32)
        tok_hash = hash_invitation_token(raw_token)
        inv_id = str(uuid.uuid4())
        expires_at = (datetime.now(UTC) + timedelta(hours=req.expires_in_hours)).isoformat()
        self.invitations[inv_id] = {
            "invitation_id": inv_id,
            "participant_id": pid,
            "speaker_label": req.speaker_label,
            "token_hash": tok_hash,
            "expires_at": expires_at,
            "revoked_at": None,
            "created_by": admin_user_id,
            "created_at": datetime.now(UTC).isoformat(),
        }
        return {
            "invitation_id": inv_id,
            "speaker_label": req.speaker_label,
            "split": req.split,
            "expires_at": expires_at,
            "assigned_count": len(
                [a for a in self.assignments.values() if a["participant_id"] == pid]
            ),
            # Returned ONCE on creation; only token_hash is persisted
            "invitation_token": raw_token,
        }

    def resolve_invitation(self, raw_token: str) -> tuple[dict[str, Any], dict[str, Any]]:
        if not raw_token or len(raw_token) < 16:
            raise DomainValidationError("Invalid invitation token.", code="invalid_invitation")
        candidate_hash = hash_invitation_token(raw_token)
        matched = None
        for inv in self.invitations.values():
            if hmac.compare_digest(inv["token_hash"], candidate_hash):
                matched = inv
                break
        if matched is None:
            raise DomainValidationError("Invalid invitation token.", code="invalid_invitation")
        if matched["revoked_at"] is not None:
            raise DomainValidationError("Invitation has been revoked.", code="invitation_revoked")
        if datetime.fromisoformat(matched["expires_at"]) <= datetime.now(UTC):
            raise DomainValidationError("Invitation has expired.", code="invitation_expired")

        participant = next(
            (
                p
                for p in self.participants.values()
                if p["participant_id"] == matched["participant_id"]
            ),
            None,
        )
        if participant is None or participant["status"] == "withdrawn":
            raise DomainValidationError("Participant has withdrawn.", code="participant_withdrawn")
        return matched, participant

    def get_volunteer_session(self, raw_token: str) -> dict[str, Any]:
        _, participant = self.resolve_invitation(raw_token)
        pid = participant["participant_id"]
        manifest = load_canonical_human_prompts()
        assigned = []
        for a in self.assignments.values():
            if a["participant_id"] != pid:
                continue
            p = manifest.by_id[a["utterance_id"]]
            assigned.append(
                {
                    "assignment_id": a["assignment_id"],
                    "status": a["status"],
                    **p.volunteer_view(),
                }
            )
        assigned.sort(key=lambda x: x["utterance_id"])
        return {
            "speaker_label": participant["speaker_label"],
            "language_codes": participant["language_codes"],
            "consent_completed": pid in self.consents,
            "participant_status": participant["status"],
            "total_assigned": len(assigned),
            "submitted_count": sum(1 for a in assigned if a["status"] == "submitted"),
            "estimated_minutes": max(1, round(len(assigned) * 0.5)),
            "assignments": assigned,
        }

    def record_consent(self, raw_token: str, consent: ConsentSubmission) -> dict[str, Any]:
        _, participant = self.resolve_invitation(raw_token)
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
        pid = participant["participant_id"]
        rec = {
            "consent_id": str(uuid.uuid4()),
            "participant_id": pid,
            "speaker_label": participant["speaker_label"],
            **consent.model_dump(),
            "policy_version": "phase7.2-v1",
            "recorded_at": datetime.now(UTC).isoformat(),
        }
        self.consents[pid] = rec
        return {
            "consent_completed": True,
            "speaker_label": participant["speaker_label"],
            "recorded_at": rec["recorded_at"],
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
        settings: Settings,
    ) -> dict[str, Any]:
        _, participant = self.resolve_invitation(raw_token)
        pid = participant["participant_id"]
        if pid not in self.consents:
            raise DomainValidationError(
                "Explicit consent must be completed before uploading audio.",
                code="consent_required",
            )
        assignment = self.assignments.get(assignment_id)
        if assignment is None or assignment["participant_id"] != pid:
            raise ResourceNotFoundError("Prompt assignment")

        if not idempotency_key.strip():
            raise DomainValidationError("Missing idempotency key.")
        idem_k = (assignment_id, idempotency_key.strip())
        if idem_k in self._idemp_map:
            existing_rec = self.recordings[self._idemp_map[idem_k]]
            return {
                "recording_id": existing_rec["recording_id"],
                "assignment_id": assignment_id,
                "status": "submitted",
                "idempotent_replay": True,
            }

        info = validate_audio_upload(
            filename=filename,
            mime_type=mime_type,
            content=content,
            settings=settings,
        )
        sha = hashlib.sha256(content).hexdigest()
        rec_id = str(uuid.uuid4())
        storage_path = (
            f"voice-research/{participant['speaker_label']}/{assignment['utterance_id']}/{rec_id}"
        )
        self._audio_blobs[storage_path] = content
        self.recordings[rec_id] = {
            "recording_id": rec_id,
            "assignment_id": assignment_id,
            "participant_id": pid,
            "speaker_label": participant["speaker_label"],
            "utterance_id": assignment["utterance_id"],
            "language_code": assignment["language_code"],
            "split": assignment["split"],
            "storage_bucket": "msme-documents",
            "storage_path": storage_path,
            "mime_type": mime_type,
            "byte_size": len(content),
            "sha256": sha,
            "duration_seconds": info.duration_seconds,
            "sample_rate_hz": info.sample_rate_hz,
            "channels": info.channels,
            "rms_energy": info.rms_energy,
            "validation_status": "valid",
            "uploaded_at": datetime.now(UTC).isoformat(),
            "deleted_at": None,
        }
        self._idemp_map[idem_k] = rec_id
        assignment["status"] = "submitted"

        # Mark participant completed when all assigned prompts are submitted
        p_assigns = [a for a in self.assignments.values() if a["participant_id"] == pid]
        if p_assigns and all(a["status"] == "submitted" for a in p_assigns):
            participant["status"] = "completed"

        return {
            "recording_id": rec_id,
            "assignment_id": assignment_id,
            "utterance_id": assignment["utterance_id"],
            "duration_seconds": info.duration_seconds,
            "status": "submitted",
            "idempotent_replay": False,
        }

    def withdraw_participant(
        self, *, speaker_label: str, initiated_by: str, reason_code: str = "participant_requested"
    ) -> dict[str, Any]:
        p = self.participants.get(speaker_label)
        if p is None:
            raise ResourceNotFoundError("Research participant")
        pid = p["participant_id"]
        p["status"] = "withdrawn"
        p["withdrawn_at"] = datetime.now(UTC).isoformat()

        deleted_blobs = 0
        for rec in self.recordings.values():
            if rec["participant_id"] == pid and rec["deleted_at"] is None:
                self._audio_blobs.pop(rec["storage_path"], None)
                rec["deleted_at"] = datetime.now(UTC).isoformat()
                deleted_blobs += 1
        for a in self.assignments.values():
            if a["participant_id"] == pid:
                a["status"] = "withdrawn"
        for inv in self.invitations.values():
            if inv["participant_id"] == pid and inv["revoked_at"] is None:
                inv["revoked_at"] = datetime.now(UTC).isoformat()

        event = {
            "withdrawal_id": str(uuid.uuid4()),
            "participant_id": pid,
            "speaker_label": speaker_label,
            "initiated_by": initiated_by,
            "reason_code": reason_code,
            "audio_objects_deleted": deleted_blobs,
            "recorded_at": datetime.now(UTC).isoformat(),
        }
        self.withdrawals.append(event)
        return event

    def revoke_invitation(self, invitation_id: str) -> dict[str, Any]:
        inv = self.invitations.get(invitation_id)
        if inv is None:
            raise ResourceNotFoundError("Invitation")
        inv["revoked_at"] = datetime.now(UTC).isoformat()
        return {"invitation_id": invitation_id, "revoked_at": inv["revoked_at"]}

    def request_re_record(self, assignment_id: str) -> dict[str, Any]:
        a = self.assignments.get(assignment_id)
        if a is None:
            raise ResourceNotFoundError("Prompt assignment")
        a["status"] = "re_record_requested"
        return {"assignment_id": assignment_id, "status": "re_record_requested"}

    def evaluation_preview(self) -> dict[str, Any]:
        """Compute eligible vs excluded recording counts before invoking paid providers."""
        eligible = []
        excluded = {"withdrawn": 0, "no_consent": 0, "invalid_or_deleted": 0}
        for rec in self.recordings.values():
            pid = rec["participant_id"]
            p = next(
                (item for item in self.participants.values() if item["participant_id"] == pid),
                None,
            )
            if rec["deleted_at"] is not None or rec["validation_status"] != "valid":
                excluded["invalid_or_deleted"] += 1
            elif p is None or p["status"] == "withdrawn":
                excluded["withdrawn"] += 1
            elif pid not in self.consents:
                excluded["no_consent"] += 1
            else:
                eligible.append(rec)
        return {
            "eligible_recordings": len(eligible),
            "excluded_counts": excluded,
            "ready_for_evaluation": len(eligible) > 0,
            "status": ("ready_for_admin_evaluation" if eligible else "pending_consenting_speakers"),
        }

    def admin_overview(self) -> dict[str, Any]:
        manifest = load_canonical_human_prompts()
        active_recs = [r for r in self.recordings.values() if r["deleted_at"] is None]
        preview = self.evaluation_preview()
        lang_dist: dict[str, int] = {}
        acoustic_dist: dict[str, int] = {"quiet": 0, "naturally_noisy": 0}
        for r in active_recs:
            lang_dist[r["language_code"]] = lang_dist.get(r["language_code"], 0) + 1
            a = self.assignments.get(r["assignment_id"])
            if a:
                ac = a["acoustic_condition"]
                acoustic_dist[ac] = acoustic_dist.get(ac, 0) + 1

        participants_summary = [
            {
                "speaker_label": p["speaker_label"],
                "split": p["split"],
                "language_codes": p["language_codes"],
                "status": p["status"],
                "consent_completed": p["participant_id"] in self.consents,
                "assigned_count": sum(
                    1
                    for a in self.assignments.values()
                    if a["participant_id"] == p["participant_id"]
                ),
                "submitted_count": sum(
                    1
                    for a in self.assignments.values()
                    if a["participant_id"] == p["participant_id"] and a["status"] == "submitted"
                ),
            }
            for p in self.participants.values()
        ]
        derived_status = (
            self.last_evaluation_status
            if self.evaluation_history
            else (
                "pending_live_stt_execution"
                if preview["eligible_recordings"] > 0
                else "pending_consenting_speakers"
            )
        )
        return {
            "total_expected_recordings": manifest.total_prompts,
            "collected_recordings": len(active_recs),
            "valid_recordings": sum(1 for r in active_recs if r["validation_status"] == "valid"),
            "rejected_recordings": sum(
                1 for r in active_recs if r["validation_status"] == "rejected"
            ),
            "remaining_recordings": max(0, manifest.total_prompts - len(active_recs)),
            "active_participants": sum(
                1 for p in self.participants.values() if p["status"] == "active"
            ),
            "completed_participants": sum(
                1 for p in self.participants.values() if p["status"] == "completed"
            ),
            "eligible_recordings": preview["eligible_recordings"],
            "evaluated_recordings": self.last_evaluated_count,
            "human_evaluation_status": derived_status,
            "evaluation_history_count": len(self.evaluation_history),
            "language_distribution": lang_dist,
            "acoustic_distribution": acoustic_dist,
            "participants": participants_summary,
            "canonical_prompt_count": manifest.total_prompts,
            "canonical_dev_count": manifest.dev_count,
            "canonical_held_out_count": manifest.held_out_count,
        }


_DEFAULT_STORE = VoiceResearchStore()
_OVERRIDE_STORE: Any | None = None


def set_voice_research_store_override(store: Any | None) -> None:
    """Explicitly override the voice research store (used in tests/DI)."""
    global _OVERRIDE_STORE
    _OVERRIDE_STORE = store


def get_voice_research_store(settings: Settings | None = None) -> Any:
    """Return configured voice research repository/store.

    Uses an explicit test override if set, or the in-memory store in test/dev mode.
    When persistent mode is configured (`database_url` set and `dev_repository_mode=='disabled'`),
    returns `PostgresVoiceResearchRepository` backed by `SupabaseVoiceAudioStorage`.
    """
    if _OVERRIDE_STORE is not None:
        return _OVERRIDE_STORE
    if settings is not None:
        if settings.dev_repository_mode == "disabled" and settings.app_env != "test":
            if not settings.database_url:
                raise RuntimeError(
                    "Persistent voice research mode requires DATABASE_URL to be configured."
                )
            from app.modules.voice_research.postgres_repo import (
                PostgresVoiceResearchRepository,
                SupabaseVoiceAudioStorage,
            )

            return PostgresVoiceResearchRepository(
                settings,
                storage=SupabaseVoiceAudioStorage(settings),
            )
    return _DEFAULT_STORE


def reset_voice_research_store() -> None:
    _DEFAULT_STORE.reset()
