"""Version 1 API endpoints for Phase 5 bounded LangGraph orchestration & checkpoints."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, UploadFile
from pydantic import BaseModel, Field

from app.adapters.llm_adapter import ConfigurableLLMAdapter
from app.adapters.providers import get_llm_adapter, get_speech_adapter
from app.adapters.speech_adapter import SarvamSpeechAdapter
from app.core.config import Settings, get_settings
from app.core.rate_limit import get_rate_limiter
from app.core.security import AuthPrincipal, get_current_principal
from app.modules.vaani_engine.confirmation import CandidateConfirmationItem
from app.orchestration.langgraph_workflow import (
    RegReadyWorkflowGraph,
    WorkflowStateResponse,
    WorkflowStepResult,
)
from app.repositories import get_case_repository
from app.repositories.knowledge_repo import get_knowledge_repository

router = APIRouter(tags=["workflow"])

PrincipalDep = Annotated[AuthPrincipal, Depends(get_current_principal)]
SettingsDep = Annotated[Settings, Depends(get_settings)]
SpeechDep = Annotated[SarvamSpeechAdapter, Depends(get_speech_adapter)]
LLMDep = Annotated[ConfigurableLLMAdapter, Depends(get_llm_adapter)]


def _get_workflow_graph(
    settings: SettingsDep,
    speech: SpeechDep,
    llm: LLMDep,
) -> RegReadyWorkflowGraph:
    repo = get_case_repository(settings)
    try:
        knowledge_repo = get_knowledge_repository(settings)
    except Exception:
        knowledge_repo = None
    return RegReadyWorkflowGraph(
        repo=repo,
        settings=settings,
        speech_adapter=speech,
        llm_adapter=llm,
        knowledge_repo=knowledge_repo,
    )


WorkflowDep = Annotated[RegReadyWorkflowGraph, Depends(_get_workflow_graph)]


class WorkflowTextTurnRequest(BaseModel):
    expected_revision: int = Field(ge=0)
    text: str = Field(min_length=1, max_length=2500)
    language_code: str = Field(default="en-IN", min_length=2, max_length=20)
    idempotency_key: str | None = None
    synthesize_reply: bool = False
    verbalize_with_llm: bool = False


class WorkflowResumeRequest(BaseModel):
    expected_revision: int = Field(ge=0)
    items: list[CandidateConfirmationItem] = Field(default_factory=list)
    presented_candidate_ids: list[str] | None = None
    fact_key: str | None = None
    value: Any = None
    is_explicit_null: bool = False
    correction_reason: str | None = None
    idempotency_key: str | None = None
    synthesize_reply: bool = False
    verbalize_with_llm: bool = False


@router.get("/cases/{case_id}/workflow/state", response_model=WorkflowStateResponse)
async def get_case_workflow_state(
    case_id: str,
    principal: PrincipalDep,
    workflow: WorkflowDep,
) -> WorkflowStateResponse:
    """Fetch persisted LangGraph checkpoint summary, pending interrupts, and staleness."""
    return workflow.get_workflow_state(case_id=case_id, principal=principal)


@router.post("/cases/{case_id}/workflow/text-turn", response_model=WorkflowStepResult)
async def run_workflow_text_turn(
    case_id: str,
    payload: WorkflowTextTurnRequest,
    principal: PrincipalDep,
    settings: SettingsDep,
    workflow: WorkflowDep,
) -> WorkflowStepResult:
    """Execute a bounded LangGraph StateGraph text turn with checkpointing & interrupts."""
    get_rate_limiter().check_and_record(
        f"voice:{principal.user_id}", settings.voice_rate_limit_per_minute
    )
    return await workflow.run_turn(
        case_id=case_id,
        principal=principal,
        expected_revision=payload.expected_revision,
        channel="text",
        language_code=payload.language_code,
        text_input=payload.text,
        idempotency_key=payload.idempotency_key,
        synthesize_reply=payload.synthesize_reply,
        verbalize_with_llm=payload.verbalize_with_llm,
    )


@router.post("/cases/{case_id}/workflow/turn", response_model=WorkflowStepResult)
async def run_workflow_voice_turn(
    case_id: str,
    principal: PrincipalDep,
    settings: SettingsDep,
    workflow: WorkflowDep,
    audio: Annotated[UploadFile, File(...)],
    expected_revision: Annotated[int, Form()],
    language_code: Annotated[str, Form()] = "unknown",
    stt_mode: Annotated[str, Form()] = "codemix",
    declared_duration_seconds: Annotated[float | None, Form()] = None,
    idempotency_key: Annotated[str | None, Form()] = None,
    synthesize_reply: Annotated[bool, Form()] = False,
    verbalize_with_llm: Annotated[bool, Form()] = False,
) -> WorkflowStepResult:
    """Execute a bounded LangGraph StateGraph voice turn with Sarvam STT & checkpointing."""
    get_rate_limiter().check_and_record(
        f"voice:{principal.user_id}", settings.voice_rate_limit_per_minute
    )
    raw_bytes = await audio.read()
    return await workflow.run_turn(
        case_id=case_id,
        principal=principal,
        expected_revision=expected_revision,
        channel="voice",
        language_code=language_code,
        audio_bytes=raw_bytes,
        audio_filename=audio.filename or "recording.wav",
        audio_mime_type=audio.content_type or "audio/wav",
        declared_duration_seconds=declared_duration_seconds,
        stt_mode=stt_mode,
        idempotency_key=idempotency_key,
        synthesize_reply=synthesize_reply,
        verbalize_with_llm=verbalize_with_llm,
    )


@router.post("/cases/{case_id}/workflow/resume", response_model=WorkflowStepResult)
async def resume_case_workflow(
    case_id: str,
    payload: WorkflowResumeRequest,
    principal: PrincipalDep,
    settings: SettingsDep,
    workflow: WorkflowDep,
) -> WorkflowStepResult:
    """Resume a paused LangGraph checkpoint using Command(resume=...)."""
    if payload.verbalize_with_llm or payload.synthesize_reply:
        get_rate_limiter().check_and_record(
            f"voice:{principal.user_id}", settings.voice_rate_limit_per_minute
        )
    return await workflow.resume_workflow(
        case_id=case_id,
        principal=principal,
        expected_revision=payload.expected_revision,
        items=payload.items,
        presented_candidate_ids=payload.presented_candidate_ids,
        fact_key=payload.fact_key,
        value=payload.value,
        is_explicit_null=payload.is_explicit_null,
        correction_reason=payload.correction_reason,
        idempotency_key=payload.idempotency_key,
        synthesize_reply=payload.synthesize_reply,
        verbalize_with_llm=payload.verbalize_with_llm,
    )
