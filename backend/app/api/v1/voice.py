"""Version 1 API endpoints for Phase 3 multilingual voice, LLM extraction, and confirmation."""

from __future__ import annotations

import base64
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, UploadFile
from pydantic import BaseModel, Field

from app.adapters.llm_adapter import ConfigurableLLMAdapter
from app.adapters.providers import get_llm_adapter, get_speech_adapter
from app.adapters.speech_adapter import SarvamSpeechAdapter
from app.core.config import Settings, get_settings
from app.core.rate_limit import get_rate_limiter
from app.core.security import AuthPrincipal, get_current_principal
from app.modules.vaani_engine import SpeechEvidenceRecord
from app.modules.vaani_engine.audio import ephemeral_audio_file, validate_audio_upload
from app.modules.vaani_engine.confirmation import CandidateConfirmationItem
from app.modules.vaani_engine.extraction import CandidateFactRecord
from app.orchestration.voice_orchestrator import (
    BoundedVoiceOrchestrator,
    ConfirmationTurnResponse,
    VoiceTurnResponse,
)
from app.repositories import BusinessCaseAggregate, VoiceProcessingMetric, get_case_repository
from app.services import DeterministicCaseService

router = APIRouter(tags=["voice"])

PrincipalDep = Annotated[AuthPrincipal, Depends(get_current_principal)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
SpeechDep = Annotated[SarvamSpeechAdapter, Depends(get_speech_adapter)]
LLMDep = Annotated[ConfigurableLLMAdapter, Depends(get_llm_adapter)]


def _get_orchestrator(
    settings: SettingsDep,
    speech: SpeechDep,
    llm: LLMDep,
) -> BoundedVoiceOrchestrator:
    repo = get_case_repository(settings)
    return BoundedVoiceOrchestrator(
        repo=repo,
        settings=settings,
        speech_adapter=speech,
        llm_adapter=llm,
    )


OrchestratorDep = Annotated[BoundedVoiceOrchestrator, Depends(_get_orchestrator)]


class TextTurnRequest(BaseModel):
    expected_revision: int = Field(ge=0)
    text: str = Field(min_length=1, max_length=2500)
    language_code: str = Field(default="en-IN", min_length=2, max_length=20)
    idempotency_key: str | None = None
    synthesize_reply: bool = False


class ConfirmCandidatesRequest(BaseModel):
    expected_revision: int = Field(ge=0)
    items: list[CandidateConfirmationItem] = Field(min_length=1)
    presented_candidate_ids: list[str] | None = None
    idempotency_key: str | None = None
    synthesize_reply: bool = False
    verbalize_with_llm: bool = False


class SpeakRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2500)
    language_code: str = Field(default="en-IN", min_length=2, max_length=20)
    speaker: str | None = None


class SpeakResponse(BaseModel):
    audio_base64: str
    mime_type: str
    language_code: str
    model: str
    speaker: str
    request_id: str | None = None
    latency_ms: int


class LanguageSwitchRequest(BaseModel):
    expected_revision: int = Field(ge=0)
    language_code: str = Field(pattern="^(en-IN|hi-IN|kn-IN|ta-IN|te-IN|bn-IN|mr-IN|gu-IN)$")


class ConversationHistoryResponse(BaseModel):
    case_id: str
    preferred_language: str
    turns: list[SpeechEvidenceRecord]
    metrics: list[VoiceProcessingMetric]


@router.post("/cases/{case_id}/voice/transcribe", response_model=SpeechEvidenceRecord)
async def transcribe_case_audio(
    case_id: str,
    principal: PrincipalDep,
    settings: SettingsDep,
    speech: SpeechDep,
    audio: Annotated[UploadFile, File(...)],
    language_code: Annotated[str, Form()] = "unknown",
    mode: Annotated[str, Form()] = "codemix",
    declared_duration_seconds: Annotated[float | None, Form()] = None,
) -> SpeechEvidenceRecord:
    """Validate and transcribe audio with Sarvam without mutating confirmed facts."""
    get_rate_limiter().check_and_record(
        f"voice:{principal.user_id}", settings.voice_rate_limit_per_minute
    )
    repo = get_case_repository(settings)
    svc = DeterministicCaseService(repo=repo, settings=settings)
    agg = svc.get_case(case_id=case_id, principal=principal)

    raw_bytes = await audio.read()
    info = validate_audio_upload(
        filename=audio.filename or "recording.wav",
        mime_type=audio.content_type or "audio/wav",
        content=raw_bytes,
        settings=settings,
        declared_duration_seconds=declared_duration_seconds,
    )

    with ephemeral_audio_file(raw_bytes, suffix=f".{info.format_name}") as tmp_path:
        stt_res = await speech.transcribe(
            tmp_path.read_bytes(),
            language_code,
            mime_type=info.normalized_mime,
            filename=info.safe_filename,
            mode=mode,
        )

    return SpeechEvidenceRecord(
        case_id=case_id,
        case_revision=agg.case_revision,
        channel="voice",
        provider_name=stt_res.provider,
        provider_model=stt_res.model,
        requested_language=stt_res.requested_language_code,
        detected_language=stt_res.detected_language_code,
        language_detection_probability=stt_res.language_detection_probability,
        raw_transcription=stt_res.transcript,
        audio_duration_seconds=info.duration_seconds,
        processing_latency_ms=stt_res.latency_ms,
        provider_request_id=stt_res.request_id,
        confidence_metadata=None,
        processing_status="completed",
    )


@router.post("/cases/{case_id}/voice/turn", response_model=VoiceTurnResponse)
async def submit_voice_turn(
    case_id: str,
    principal: PrincipalDep,
    settings: SettingsDep,
    orchestrator: OrchestratorDep,
    audio: Annotated[UploadFile, File(...)],
    expected_revision: Annotated[int, Form()],
    language_code: Annotated[str, Form()] = "unknown",
    stt_mode: Annotated[str, Form()] = "codemix",
    declared_duration_seconds: Annotated[float | None, Form()] = None,
    idempotency_key: Annotated[str | None, Form()] = None,
    synthesize_reply: Annotated[bool, Form()] = False,
) -> VoiceTurnResponse:
    """Process authenticated voice turn: validate -> STT -> Gemini candidate extraction."""
    get_rate_limiter().check_and_record(
        f"voice:{principal.user_id}", settings.voice_rate_limit_per_minute
    )
    raw_bytes = await audio.read()
    return await orchestrator.process_voice_or_text_turn(
        case_id=case_id,
        principal=principal,
        expected_revision=expected_revision,
        channel="voice",
        language_code=language_code,
        idempotency_key=idempotency_key,
        audio_bytes=raw_bytes,
        audio_filename=audio.filename or "recording.wav",
        audio_mime_type=audio.content_type or "audio/wav",
        declared_duration_seconds=declared_duration_seconds,
        synthesize_reply=synthesize_reply,
        stt_mode=stt_mode,
    )


@router.post("/cases/{case_id}/voice/text-turn", response_model=VoiceTurnResponse)
async def submit_text_turn(
    case_id: str,
    payload: TextTurnRequest,
    principal: PrincipalDep,
    settings: SettingsDep,
    orchestrator: OrchestratorDep,
) -> VoiceTurnResponse:
    """Process authenticated text fallback turn through structured candidate extraction."""
    get_rate_limiter().check_and_record(
        f"voice:{principal.user_id}", settings.voice_rate_limit_per_minute
    )
    return await orchestrator.process_voice_or_text_turn(
        case_id=case_id,
        principal=principal,
        expected_revision=payload.expected_revision,
        channel="text",
        language_code=payload.language_code,
        idempotency_key=payload.idempotency_key,
        text_input=payload.text,
        synthesize_reply=payload.synthesize_reply,
    )


@router.get("/cases/{case_id}/candidates", response_model=list[CandidateFactRecord])
async def list_case_candidates(
    case_id: str,
    principal: PrincipalDep,
    settings: SettingsDep,
) -> list[CandidateFactRecord]:
    """Return candidate facts (pending, ambiguous, confirmed, corrected, rejected, stale)."""
    repo = get_case_repository(settings)
    svc = DeterministicCaseService(repo=repo, settings=settings)
    return svc.get_case(case_id=case_id, principal=principal).pending_candidates


@router.post("/cases/{case_id}/candidates/confirm", response_model=ConfirmationTurnResponse)
async def confirm_case_candidates(
    case_id: str,
    payload: ConfirmCandidatesRequest,
    principal: PrincipalDep,
    settings: SettingsDep,
    orchestrator: OrchestratorDep,
) -> ConfirmationTurnResponse:
    """Confirm, correct, or reject extracted candidates and invoke PathDelta evaluation."""
    if payload.verbalize_with_llm or payload.synthesize_reply:
        get_rate_limiter().check_and_record(
            f"voice:{principal.user_id}", settings.voice_rate_limit_per_minute
        )
    return await orchestrator.confirm_candidates_and_evaluate(
        case_id=case_id,
        principal=principal,
        expected_revision=payload.expected_revision,
        items=payload.items,
        presented_candidate_ids=payload.presented_candidate_ids,
        idempotency_key=payload.idempotency_key,
        synthesize_reply=payload.synthesize_reply,
        verbalize_with_llm=payload.verbalize_with_llm,
    )


@router.post("/cases/{case_id}/voice/speak", response_model=SpeakResponse)
async def synthesize_case_speech(
    case_id: str,
    payload: SpeakRequest,
    principal: PrincipalDep,
    settings: SettingsDep,
    speech: SpeechDep,
) -> SpeakResponse:
    """Stateless TTS synthesis (and repeat-previous playback) without mutating case state."""
    get_rate_limiter().check_and_record(
        f"voice:{principal.user_id}", settings.voice_rate_limit_per_minute
    )
    repo = get_case_repository(settings)
    svc = DeterministicCaseService(repo=repo, settings=settings)
    svc.get_case(case_id=case_id, principal=principal)

    tts_res = await speech.synthesize(
        text=payload.text,
        language_code=payload.language_code,
        speaker=payload.speaker,
    )
    return SpeakResponse(
        audio_base64=base64.b64encode(tts_res.audio_bytes).decode("ascii"),
        mime_type=tts_res.mime_type,
        language_code=tts_res.language_code,
        model=tts_res.model,
        speaker=tts_res.speaker,
        request_id=tts_res.request_id,
        latency_ms=tts_res.latency_ms,
    )


@router.get("/cases/{case_id}/conversation", response_model=ConversationHistoryResponse)
async def get_conversation_history(
    case_id: str,
    principal: PrincipalDep,
    settings: SettingsDep,
) -> ConversationHistoryResponse:
    """Return case speech/text turn evidence records and observed processing telemetry."""
    repo = get_case_repository(settings)
    svc = DeterministicCaseService(repo=repo, settings=settings)
    agg = svc.get_case(case_id=case_id, principal=principal)
    return ConversationHistoryResponse(
        case_id=agg.case_id,
        preferred_language=agg.preferred_language,
        turns=agg.conversation_turns,
        metrics=agg.processing_metrics,
    )


@router.patch("/cases/{case_id}/language", response_model=BusinessCaseAggregate)
async def switch_case_language(
    case_id: str,
    payload: LanguageSwitchRequest,
    principal: PrincipalDep,
    orchestrator: OrchestratorDep,
) -> BusinessCaseAggregate:
    """Switch active case interaction language mid-session while keeping confirmed facts."""
    return orchestrator.switch_language(
        case_id=case_id,
        principal=principal,
        expected_revision=payload.expected_revision,
        language_code=payload.language_code,
    )
