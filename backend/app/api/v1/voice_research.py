"""FastAPI routes for the Phase 7.2 Human Voice Research & Recording Portal."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, Header, UploadFile, status
from pydantic import BaseModel, ConfigDict

from app.core.config import Settings, get_settings
from app.core.exceptions import DomainValidationError
from app.core.security import AuthPrincipal, UserRole, require_roles
from app.modules.evaluation_harness.human_prompts import load_canonical_human_prompts
from app.modules.evaluation_harness.voice_suite import evaluate_human_recorded_cohort
from app.modules.synthetic_journey import build_synthetic_fact_schemas
from app.modules.voice_research import (
    ConsentSubmission,
    CreateInvitationRequest,
    get_voice_research_store,
)

router = APIRouter(tags=["voice-research"])


class SessionExchangeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    invitation_token: str


class WithdrawRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason_code: str = "participant_requested"


def _require_invite_header(
    x_invitation_token: Annotated[str | None, Header(alias="X-Invitation-Token")] = None,
) -> str:
    if not x_invitation_token or not x_invitation_token.strip():
        raise DomainValidationError(
            "Missing X-Invitation-Token header.", code="missing_invitation_token"
        )
    return x_invitation_token.strip()


InviteTokenDep = Annotated[str, Depends(_require_invite_header)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
AdminDep = Annotated[AuthPrincipal, Depends(require_roles(UserRole.ADMIN))]


@router.post("/voice-research/session")
def exchange_volunteer_session(
    payload: SessionExchangeRequest,
    settings: SettingsDep,
) -> dict[str, Any]:
    """Validate an expiring, revocable invitation token and return safe volunteer assignments."""
    store = get_voice_research_store(settings)
    return store.get_volunteer_session(payload.invitation_token)


@router.post("/voice-research/consent")
def submit_volunteer_consent(
    payload: ConsentSubmission,
    token: InviteTokenDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    """Record six independent explicit consent confirmations for the invited speaker."""
    store = get_voice_research_store(settings)
    return store.record_consent(token, payload)


@router.post("/voice-research/recordings", status_code=status.HTTP_201_CREATED)
async def upload_volunteer_recording(
    assignment_id: Annotated[str, Form()],
    idempotency_key: Annotated[str, Form()],
    audio_file: Annotated[UploadFile, File()],
    token: InviteTokenDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    """Validate and store a consenting volunteer's audio clip (zero paid provider calls)."""
    content = await audio_file.read()
    store = get_voice_research_store(settings)
    return store.submit_recording(
        raw_token=token,
        assignment_id=assignment_id,
        idempotency_key=idempotency_key,
        filename=audio_file.filename or "recording.webm",
        mime_type=audio_file.content_type or "audio/webm",
        content=content,
        settings=settings,
    )


@router.post("/voice-research/withdraw")
def withdraw_volunteer(
    payload: WithdrawRequest,
    token: InviteTokenDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    """Allow an invited participant to withdraw and delete their stored recordings."""
    store = get_voice_research_store(settings)
    _, participant = store.resolve_invitation(token)
    return store.withdraw_participant(
        speaker_label=participant["speaker_label"],
        initiated_by="participant",
        reason_code=payload.reason_code,
    )


# ---------------- Admin-only Voice Research Management ----------------


@router.get("/admin/voice-research/overview")
def admin_voice_research_overview(principal: AdminDep, settings: SettingsDep) -> dict[str, Any]:
    _ = principal
    return get_voice_research_store(settings).admin_overview()


@router.post("/admin/voice-research/invitations", status_code=status.HTTP_201_CREATED)
def admin_create_voice_invitation(
    payload: CreateInvitationRequest,
    principal: AdminDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    return get_voice_research_store(settings).create_invitation(
        payload, admin_user_id=principal.user_id
    )


@router.post("/admin/voice-research/invitations/{invitation_id}/revoke")
def admin_revoke_voice_invitation(
    invitation_id: str,
    principal: AdminDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    _ = principal
    return get_voice_research_store(settings).revoke_invitation(invitation_id)


@router.post("/admin/voice-research/assignments/{assignment_id}/re-record")
def admin_request_re_record(
    assignment_id: str,
    principal: AdminDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    _ = principal
    return get_voice_research_store(settings).request_re_record(assignment_id)


@router.post("/admin/voice-research/participants/{speaker_label}/withdraw")
def admin_withdraw_participant(
    speaker_label: str,
    principal: AdminDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    _ = principal
    return get_voice_research_store(settings).withdraw_participant(
        speaker_label=speaker_label,
        initiated_by="admin",
        reason_code="admin_withdrawal",
    )


@router.get("/admin/voice-research/allocations")
def admin_voice_research_allocations(principal: AdminDep) -> dict[str, Any]:
    """Return predefined canonical 12-speaker allocation so admins avoid manual prompt typing."""
    _ = principal
    import sys
    from collections import defaultdict
    from pathlib import Path

    scripts_dir = str(Path(__file__).resolve().parents[3])
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    from scripts.generate_human_allocation import build_speaker_allocation

    rows = build_speaker_allocation()
    by_spk: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"split": "", "language_codes": [], "utterance_ids": []}
    )
    for r in rows:
        b = by_spk[r["speaker_label"]]
        b["speaker_label"] = r["speaker_label"]
        b["split"] = r["split"]
        if r["language_code"] not in b["language_codes"]:
            b["language_codes"].append(r["language_code"])
        b["utterance_ids"].append(r["utterance_id"])
    return {"allocations": [by_spk[k] for k in sorted(by_spk.keys())]}


@router.get("/admin/voice-research/evaluate/preview")
def admin_evaluate_preview(principal: AdminDep, settings: SettingsDep) -> dict[str, Any]:
    """Safe preview of eligible vs excluded recordings before invoking paid providers."""
    _ = principal
    return get_voice_research_store(settings).evaluation_preview()


@router.post("/admin/voice-research/evaluate")
async def admin_evaluate_voice_research(
    principal: AdminDep,
    settings: SettingsDep,
    live: bool = False,
) -> dict[str, Any]:
    """Admin-only trigger loading ACTUAL eligible consented recordings into evaluator."""
    _ = principal
    store = get_voice_research_store(settings)
    preview = store.evaluation_preview()
    manifest = load_canonical_human_prompts()
    schemas = build_synthetic_fact_schemas()

    eligible_utterances: list[dict[str, Any]] = []
    for rec in store.recordings.values():
        pid = rec["participant_id"]
        p = next(
            (item for item in store.participants.values() if item["participant_id"] == pid),
            None,
        )
        if (
            rec["deleted_at"] is None
            and rec["validation_status"] == "valid"
            and p is not None
            and p["status"] != "withdrawn"
            and pid in store.consents
        ):
            spec = manifest.by_id[rec["utterance_id"]]
            eligible_utterances.append(
                {
                    "utterance_id": spec.utterance_id,
                    "speaker_label": rec["speaker_label"],
                    "split": rec["split"],
                    "language_code": rec["language_code"],
                    "audio_origin": "human_recorded",
                    "audio_file": rec["storage_path"],
                    "audio_sha256": rec["sha256"],
                    "reference_transcript": spec.reference_transcript,
                    "expected_facts": spec.expected_facts,
                    "expected_ambiguous": spec.expected_ambiguous,
                    "categories": spec.categories,
                }
            )

    cohort, outcomes = await evaluate_human_recorded_cohort(
        human_utterances=eligible_utterances,
        manifest_specs={k: v.model_dump() for k, v in manifest.by_id.items()},
        schemas=schemas,
        live=live,
        settings=settings,
    )
    store.last_evaluation_status = str(cohort.get("status") or "pending_consenting_speakers")
    store.last_evaluated_count = int(cohort.get("completed_evaluations") or 0)
    store.evaluation_history.append(
        {"status": store.last_evaluation_status, "eligible": len(eligible_utterances)}
    )
    return {"cohort": cohort, "preview": preview, "outcomes_count": len(outcomes)}
