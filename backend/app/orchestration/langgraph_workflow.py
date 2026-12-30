"""Genuine LangGraph bounded StateGraph workflow with interrupt/resume & checkpoints."""

from __future__ import annotations

import base64
import hashlib
import logging
import time
import uuid
from datetime import date
from typing import Any, TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from pydantic import BaseModel, Field

from app.adapters.llm_adapter import ConfigurableLLMAdapter
from app.adapters.speech_adapter import SarvamSpeechAdapter
from app.core.config import Settings
from app.core.exceptions import (
    DomainValidationError,
    ExternalProviderError,
    ProviderUnconfiguredError,
    RevisionConflictError,
)
from app.core.security import AuthPrincipal
from app.modules.business_context import (
    BusinessContextManager,
    FactUpdateInput,
)
from app.modules.knowledge_engine import (
    CitationClaim,
    CitationGuard,
    ConfigurableEmbeddingAdapter,
    LocalHybridRetriever,
    RetrievalMode,
    RetrievalQueryFilter,
    SourceEnvironmentClass,
    StatementClassification,
)
from app.modules.knowledge_engine.manifest_citations import (
    MANIFEST_SOURCE_CODE,
    MANIFEST_SOURCE_VERSION,
    source_matches_manifest,
    supports_manifest,
    verified_manifest_clauses,
)
from app.modules.readiness_pack import (
    PackType,
    ReadinessOutcome,
    StructuredSourceCitation,
)
from app.modules.synthetic_journey import SYNTHETIC_SOURCE_REF
from app.modules.vaani_engine import SpeechEvidenceRecord
from app.modules.vaani_engine.audio import ephemeral_audio_file, validate_audio_upload
from app.modules.vaani_engine.confirmation import (
    CandidateConfirmationItem,
    VoiceConfirmationEngine,
    format_readback_confirmation,
)
from app.modules.vaani_engine.extraction import (
    CandidateFactRecord,
    UtteranceIntent,
    extract_candidate_facts_with_llm,
)
from app.modules.vaani_engine.responses import (
    OFFICIAL_APPROVAL_REFUSAL_TEMPLATES,
    PROMPT_INJECTION_REFUSAL_TEMPLATES,
    build_deterministic_turn_response,
    localize_question_prompt,
    verbalize_with_bounded_llm,
)
from app.orchestration.checkpointer import (
    RegReadyCheckpointSaver,
    WorkflowCheckpointRecord,
)
from app.repositories import (
    AuditEventRecord,
    BusinessCaseAggregate,
    CaseRepository,
    VoiceProcessingMetric,
)
from app.repositories.knowledge_repo import KnowledgeRepository, PostgresKnowledgeRepository
from app.services import DeterministicCaseService

logger = logging.getLogger(__name__)


class _TransientAudioBuffer:
    """Ephemeral in-memory holding slot keyed by turn_id; deleted before checkpointing."""

    def __init__(self) -> None:
        self._items: dict[str, tuple[bytes, str, str, float | None, str | None]] = {}

    def put(
        self,
        key: str,
        payload: tuple[bytes, str, str, float | None, str | None],
    ) -> None:
        self._items[key] = payload

    def pop(self, key: str) -> tuple[bytes, str, str, float | None, str | None] | None:
        return self._items.pop(key, None)


_TRANSIENT_AUDIO = _TransientAudioBuffer()


class RegReadyGraphState(TypedDict, total=False):
    """Sanitized serializable state flowing through the bounded 7-step LangGraph."""

    case_id: str
    owner_user_id: str
    app_role: str
    expected_revision: int
    current_revision: int
    ruleset_version: str
    turn_id: str
    channel: str
    language_code: str
    stt_mode: str | None
    idempotency_key: str | None
    text_input: str
    audio_present: bool
    audio_sha256: str | None
    stt_mode: str | None
    synthesize_reply: bool
    raw_transcript: str
    intent: str
    pending_candidate_ids: list[str]
    confirmed_fact_keys: list[str]
    corrected_fact_keys: list[str]
    rejected_candidate_ids: list[str]
    changed_keys: list[str]
    last_version_id: str | None
    trigger_reason: str
    retrieved_citation_count: int
    retrieved_citations: list[dict[str, Any]]
    retrieval_abstained: bool
    retrieval_abstention_reason: str | None
    citation_suppressed: bool
    source_conflict_warnings: list[str]
    next_step: str
    workflow_status: str
    response_text: str
    response_language: str
    verbalize_with_llm: bool
    interrupted_for_confirmation: bool
    replayed_turn: bool
    recoverable_error: str | None
    stt_status: str
    stt_latency_ms: int | None
    llm_status: str
    llm_latency_ms: int | None
    confirmation_latency_ms: float | None
    rule_latency_ms: float | None
    db_latency_ms: float
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    retry_count: int
    stt_model: str | None
    llm_model: str | None


class WorkflowStepResult(BaseModel):
    """API response returned by LangGraph turn or resume endpoints."""

    case: BusinessCaseAggregate
    workflow_status: str
    interrupted: bool = False
    interrupt_payload: dict[str, Any] | None = None
    checkpoint: WorkflowCheckpointRecord | None = None
    turn_record: SpeechEvidenceRecord | None = None
    intent: str = "workflow_step"
    candidates: list[CandidateFactRecord] = Field(default_factory=list)
    confirmed_fact_keys: list[str] = Field(default_factory=list)
    corrected_fact_keys: list[str] = Field(default_factory=list)
    rejected_candidate_ids: list[str] = Field(default_factory=list)
    response_text: str
    response_language: str
    tts_status: str = "not_requested"
    tts_error: str | None = None
    audio_base64: str | None = None
    audio_mime_type: str | None = None
    recoverable_error: str | None = None
    metrics: VoiceProcessingMetric | None = None


class WorkflowStateResponse(BaseModel):
    """Persisted checkpoint and resumability view for frontend recovery."""

    case_id: str
    case_revision: int
    ruleset_version: str
    has_checkpoint: bool
    checkpoint: WorkflowCheckpointRecord | None = None
    pending_candidates: list[CandidateFactRecord] = Field(default_factory=list)
    next_question: dict[str, Any] | None = None


class RegReadyWorkflowGraph:
    """Compiled bounded LangGraph StateGraph coordinating Phase 1-5 domain engines."""

    NODE_ORDER: tuple[str, ...] = (
        "ingest_input",
        "transcribe_if_audio",
        "extract_candidate_facts",
        "check_critical_confirmation",
        "retrieve_grounded_citations",
        "evaluate_deterministic_rules",
        "decide_next_step",
        "persist_checkpoint",
    )

    def __init__(
        self,
        *,
        repo: CaseRepository,
        settings: Settings,
        speech_adapter: SarvamSpeechAdapter,
        llm_adapter: ConfigurableLLMAdapter,
        knowledge_repo: KnowledgeRepository | None = None,
    ) -> None:
        self._repo = repo
        self._settings = settings
        self._speech = speech_adapter
        self._llm = llm_adapter
        self._knowledge_repo = knowledge_repo
        self._case_service = DeterministicCaseService(repo=repo, settings=settings)
        self._checkpointer = RegReadyCheckpointSaver(settings=settings)
        self._graph = self._compile_graph()

    def _compile_graph(self) -> Any:
        builder = StateGraph(RegReadyGraphState)
        builder.add_node("ingest_input", self._node_ingest_input)
        builder.add_node("transcribe_if_audio", self._node_transcribe_if_audio)
        builder.add_node("extract_candidate_facts", self._node_extract_candidate_facts)
        builder.add_node("check_critical_confirmation", self._node_check_critical_confirmation)
        builder.add_node("retrieve_grounded_citations", self._node_retrieve_grounded_citations)
        builder.add_node("evaluate_deterministic_rules", self._node_evaluate_deterministic_rules)
        builder.add_node("decide_next_step", self._node_decide_next_step)
        builder.add_node("persist_checkpoint", self._node_persist_checkpoint)

        builder.add_edge(START, "ingest_input")
        builder.add_edge("ingest_input", "transcribe_if_audio")
        builder.add_edge("transcribe_if_audio", "extract_candidate_facts")
        builder.add_edge("extract_candidate_facts", "check_critical_confirmation")
        builder.add_edge("check_critical_confirmation", "retrieve_grounded_citations")
        builder.add_edge("retrieve_grounded_citations", "evaluate_deterministic_rules")
        builder.add_edge("evaluate_deterministic_rules", "decide_next_step")
        builder.add_edge("decide_next_step", "persist_checkpoint")
        builder.add_edge("persist_checkpoint", END)

        return builder.compile(checkpointer=self._checkpointer)

    @staticmethod
    def _principal_from_state(state: RegReadyGraphState) -> AuthPrincipal:
        from app.core.security import UserRole

        return AuthPrincipal(
            user_id=str(state["owner_user_id"]),
            role=UserRole(str(state.get("app_role") or "msme_applicant")),
        )

    def _run_config(
        self,
        *,
        case_id: str,
        principal: AuthPrincipal,
        case_revision: int,
        ruleset_version: str,
        workflow_status: str = "running",
    ) -> RunnableConfig:
        return {
            "configurable": {
                "thread_id": case_id,
                "checkpoint_ns": "",
                "case_id": case_id,
                "owner_user_id": principal.user_id,
                "app_role": principal.role.value,
                "case_revision": case_revision,
                "ruleset_version": ruleset_version,
                "workflow_status": workflow_status,
            }
        }

    @staticmethod
    def _build_turn_idempotency_payload(
        *,
        channel: str,
        language_code: str,
        text_input: str | None,
        audio_sha256: str | None,
        stt_mode: str | None = None,
        synthesize_reply: bool = False,
        verbalize_with_llm: bool = False,
    ) -> dict[str, Any]:
        return {
            "channel": channel,
            "language_code": language_code,
            "text_input": (text_input or "").strip(),
            "audio_sha256": audio_sha256,
            "stt_mode": stt_mode,
            "synthesize_reply": synthesize_reply,
            "verbalize_with_llm": verbalize_with_llm,
        }

    # ------------------------------------------------------------------
    # Graph Nodes
    # ------------------------------------------------------------------

    async def _node_ingest_input(self, state: RegReadyGraphState) -> dict[str, Any]:
        principal = self._principal_from_state(state)
        t0 = time.perf_counter_ns()
        aggregate = self._repo.get_case(state["case_id"], principal=principal)
        db_ms = (time.perf_counter_ns() - t0) / 1_000_000.0
        self._case_service._enforce_case_access(aggregate, principal, write=True)

        replayed, _, _ = self._case_service._check_idempotency(
            aggregate,
            scope="workflow_turn",
            idempotency_key=state.get("idempotency_key"),
            payload=self._build_turn_idempotency_payload(
                channel=str(state.get("channel") or "text"),
                language_code=str(state.get("language_code") or "en-IN"),
                text_input=state.get("text_input"),
                audio_sha256=state.get("audio_sha256"),
                stt_mode=state.get("stt_mode"),
                synthesize_reply=bool(state.get("synthesize_reply", False)),
                verbalize_with_llm=bool(state.get("verbalize_with_llm", False)),
            ),
        )
        if replayed:
            _TRANSIENT_AUDIO.pop(str(state["turn_id"]))
            return {
                "replayed_turn": True,
                "current_revision": aggregate.case_revision,
                "db_latency_ms": round(db_ms, 3),
                "intent": "replayed_turn",
                "response_language": aggregate.preferred_language,
                "workflow_status": aggregate.status,
            }

        expected_rev = int(state["expected_revision"])
        if aggregate.case_revision != expected_rev:
            _TRANSIENT_AUDIO.pop(str(state["turn_id"]))
            raise RevisionConflictError(expected_rev, aggregate.case_revision)

        return {
            "replayed_turn": False,
            "current_revision": aggregate.case_revision,
            "db_latency_ms": round(db_ms, 3),
            "response_language": aggregate.preferred_language,
            "workflow_status": "running",
        }

    async def _node_transcribe_if_audio(self, state: RegReadyGraphState) -> dict[str, Any]:
        if state.get("replayed_turn"):
            return {}
        turn_id = str(state["turn_id"])
        channel = str(state.get("channel") or "text")
        lang = str(state.get("language_code") or "en-IN")
        audio_slot = _TRANSIENT_AUDIO.pop(turn_id)

        if channel != "voice":
            raw_text = str(state.get("text_input") or "").strip()
            return {
                "raw_transcript": raw_text,
                "stt_status": "not_run",
                "stt_latency_ms": None,
                "retry_count": 0,
                "stt_model": None,
            }

        if audio_slot is None:
            raise DomainValidationError(
                "Missing ephemeral audio buffer for voice turn.",
                code="missing_audio_payload",
            )
        audio_bytes, filename, mime_type, declared_dur, stt_mode = audio_slot
        info = validate_audio_upload(
            filename=filename,
            mime_type=mime_type,
            content=audio_bytes,
            settings=self._settings,
            declared_duration_seconds=declared_dur,
        )
        try:
            with ephemeral_audio_file(audio_bytes, suffix=f".{info.format_name}") as tmp_path:
                raw_audio = tmp_path.read_bytes()
                stt_res = await self._speech.transcribe(
                    raw_audio,
                    lang,
                    mime_type=info.normalized_mime,
                    filename=audio_info_name(info.safe_filename),
                    mode=stt_mode,
                    keyterms=[
                        "lakh",
                        "crore",
                        "turnover",
                        "employees",
                        "manufacturing",
                        "service",
                        "trading",
                        "GST",
                        "UDYAM",
                        "hazardous",
                    ],
                )
        except (ProviderUnconfiguredError, ExternalProviderError) as exc:
            err_msg = getattr(exc, "message", str(exc))
            return {
                "raw_transcript": "",
                "stt_status": "failed",
                "recoverable_error": f"STT unavailable ({err_msg}). Use text input fallback.",
                "workflow_status": "failed_recoverable",
            }

        return {
            "raw_transcript": stt_res.transcript,
            "stt_status": "succeeded",
            "stt_latency_ms": stt_res.latency_ms,
            "retry_count": stt_res.retry_count,
            "stt_model": stt_res.model,
            "recoverable_error": None,
        }

    async def _node_extract_candidate_facts(self, state: RegReadyGraphState) -> dict[str, Any]:
        if state.get("replayed_turn") or state.get("recoverable_error"):
            return {}
        principal = self._principal_from_state(state)
        aggregate = self._repo.get_case(state["case_id"], principal=principal)
        manifest = self._case_service._active_manifest()
        turn_id = str(state["turn_id"])
        channel = str(state.get("channel") or "text")
        lang = str(state.get("language_code") or "en-IN")
        raw_transcript = str(state.get("raw_transcript") or "")
        next_rev = aggregate.case_revision + 1

        prov_name = (
            self._settings.sarvam_stt_model if channel == "voice" else "text_fallback"
        )
        turn_rec = SpeechEvidenceRecord(
            turn_id=turn_id,
            case_id=aggregate.case_id,
            case_revision=next_rev,
            channel=channel,
            provider_name=prov_name,
            provider_model=str(state.get("stt_model") or "text"),
            requested_language=lang,
            raw_transcription=raw_transcript,
            processing_latency_ms=int(state.get("stt_latency_ms") or 0),
            confidence_metadata=None,
            processing_status="completed",
        )

        pending_ids = [
            c.candidate_id
            for c in aggregate.pending_candidates
            if c.confirmation_state == "unconfirmed"
        ]
        try:
            extraction = await extract_candidate_facts_with_llm(
                llm_adapter=self._llm,
                manifest=manifest,
                transcript=raw_transcript,
                turn_id=turn_id,
                case_revision=next_rev,
                pending_candidate_ids=pending_ids,
            )
        except (ProviderUnconfiguredError, ExternalProviderError) as exc:
            err_msg = getattr(exc, "message", str(exc))
            return {
                "llm_status": "failed",
                "recoverable_error": (
                    f"Extraction provider failed ({err_msg}). Retry or enter manually."
                ),
                "workflow_status": "failed_recoverable",
            }

        resp_lang = aggregate.preferred_language
        if extraction.target_language_switch in {"en-IN", "hi-IN", "kn-IN"}:
            resp_lang = extraction.target_language_switch
            aggregate.preferred_language = resp_lang

        # Handle boundary refusals safely without advancing facts
        if extraction.prompt_injection_flagged or (
            extraction.intent == UtteranceIntent.PROMPT_INJECTION_OR_OFFTOPIC
        ):
            msg = PROMPT_INJECTION_REFUSAL_TEMPLATES.get(
                resp_lang, PROMPT_INJECTION_REFUSAL_TEMPLATES["en-IN"]
            )
            aggregate.conversation_turns.append(turn_rec)
            aggregate.case_revision = next_rev
            aggregate.audit_logs.append(
                AuditEventRecord(
                    case_id=aggregate.case_id,
                    actor_user_id=principal.user_id,
                    actor_role=principal.role.value,
                    event_type="security_alert",
                    action="langgraph_prompt_injection_refused",
                    case_revision=next_rev,
                    detail={"turn_id": turn_id},
                )
            )
            self._repo.save_case_with_revision_check(
                aggregate, expected_revision=next_rev - 1, principal=principal
            )
            return {
                "current_revision": next_rev,
                "intent": extraction.intent.value,
                "pending_candidate_ids": [],
                "response_text": msg,
                "response_language": resp_lang,
                "llm_status": "screened",
                "llm_latency_ms": extraction.latency_ms,
                "prompt_tokens": extraction.prompt_tokens,
                "completion_tokens": extraction.completion_tokens,
                "total_tokens": extraction.total_tokens,
                "llm_model": extraction.llm_model,
                "workflow_status": "completed",
                "trigger_reason": "security_screen_refusal",
            }

        if extraction.intent == UtteranceIntent.REQUEST_OFFICIAL_APPROVAL:
            msg = OFFICIAL_APPROVAL_REFUSAL_TEMPLATES.get(
                resp_lang, OFFICIAL_APPROVAL_REFUSAL_TEMPLATES["en-IN"]
            )
            aggregate.conversation_turns.append(turn_rec)
            aggregate.case_revision = next_rev
            aggregate.audit_logs.append(
                AuditEventRecord(
                    case_id=aggregate.case_id,
                    actor_user_id=principal.user_id,
                    actor_role=principal.role.value,
                    event_type="security_boundary",
                    action="langgraph_official_approval_refused",
                    case_revision=next_rev,
                    detail={"turn_id": turn_id},
                )
            )
            self._repo.save_case_with_revision_check(
                aggregate, expected_revision=next_rev - 1, principal=principal
            )
            return {
                "current_revision": next_rev,
                "intent": extraction.intent.value,
                "pending_candidate_ids": [],
                "response_text": msg,
                "response_language": resp_lang,
                "llm_status": "succeeded",
                "llm_latency_ms": extraction.latency_ms,
                "prompt_tokens": extraction.prompt_tokens,
                "completion_tokens": extraction.completion_tokens,
                "total_tokens": extraction.total_tokens,
                "llm_model": extraction.llm_model,
                "workflow_status": "completed",
                "trigger_reason": "official_approval_refused",
            }

        # Mark older unconfirmed candidates stale before appending new turn candidates
        for old_c in aggregate.pending_candidates:
            if old_c.confirmation_state == "unconfirmed":
                old_c.confirmation_state = "stale"
        aggregate.conversation_turns.append(turn_rec)
        aggregate.pending_candidates.extend(extraction.candidates)
        aggregate.case_revision = next_rev
        if state.get("idempotency_key"):
            _, scoped_key, payload_hash = self._case_service._check_idempotency(
                aggregate,
                scope="workflow_turn",
                idempotency_key=state.get("idempotency_key"),
                payload=self._build_turn_idempotency_payload(
                    channel=channel,
                    language_code=lang,
                    text_input=state.get("text_input"),
                    audio_sha256=state.get("audio_sha256"),
                    stt_mode=state.get("stt_mode"),
                    synthesize_reply=bool(state.get("synthesize_reply", False)),
                    verbalize_with_llm=bool(state.get("verbalize_with_llm", False)),
                ),
            )
            if scoped_key and payload_hash:
                aggregate.idempotency_keys_seen.append(str(state["idempotency_key"]))
                aggregate.idempotency_payloads[scoped_key] = payload_hash

        aggregate.audit_logs.append(
            AuditEventRecord(
                case_id=aggregate.case_id,
                actor_user_id=principal.user_id,
                actor_role=principal.role.value,
                event_type="voice_turn_processed",
                action=f"langgraph_{channel}_{extraction.intent.value}",
                case_revision=next_rev,
                detail={
                    "turn_id": turn_id,
                    "candidate_count": len(extraction.candidates),
                },
            )
        )
        saved = self._repo.save_case_with_revision_check(
            aggregate,
            expected_revision=next_rev - 1,
            principal=principal,
        )

        new_pending_ids = [c.candidate_id for c in extraction.candidates]
        readback = (
            format_readback_confirmation(extraction.candidates, resp_lang)
            if extraction.candidates
            else ""
        )
        return {
            "current_revision": saved.case_revision,
            "intent": extraction.intent.value,
            "pending_candidate_ids": new_pending_ids,
            "response_text": readback,
            "response_language": resp_lang,
            "llm_status": "succeeded" if extraction.llm_model else "screened",
            "llm_latency_ms": extraction.latency_ms,
            "prompt_tokens": extraction.prompt_tokens,
            "completion_tokens": extraction.completion_tokens,
            "total_tokens": extraction.total_tokens,
            "llm_model": extraction.llm_model,
            "retry_count": int(state.get("retry_count") or 0)
            + getattr(self._llm, "_last_retry_count", 0),
        }

    async def _node_check_critical_confirmation(self, state: RegReadyGraphState) -> dict[str, Any]:
        if state.get("replayed_turn") or state.get("recoverable_error"):
            return {}
        if state.get("trigger_reason") in {"security_screen_refusal", "official_approval_refused"}:
            return {}

        principal = self._principal_from_state(state)
        aggregate = self._repo.get_case(state["case_id"], principal=principal)
        pending_cands = [
            c for c in aggregate.pending_candidates if c.confirmation_state == "unconfirmed"
        ]
        next_q = (
            aggregate.latest_question_plan.next_question
            if aggregate.latest_question_plan
            else None
        )

        # Pause cleanly using real LangGraph interrupt() when confirmation or missing input needed
        should_interrupt = bool(pending_cands) or (
            not state.get("changed_keys")
            and next_q is not None
            and not str(state.get("raw_transcript") or "").strip()
        )
        if not pending_cands and not should_interrupt:
            # No new candidates extracted from text/voice: evaluate current missing question plan
            return {
                "interrupted_for_confirmation": False,
                "confirmed_fact_keys": [],
                "corrected_fact_keys": [],
                "rejected_candidate_ids": [],
                "changed_keys": [],
                "trigger_reason": "langgraph_turn_no_new_facts",
            }

        prompt_text = str(state.get("response_text") or "")
        if not prompt_text and pending_cands:
            prompt_text = format_readback_confirmation(
                pending_cands, aggregate.preferred_language
            )
        elif not prompt_text and next_q is not None:
            prompt_text = localize_question_prompt(next_q, aggregate.preferred_language)

        resume_data = interrupt(
            {
                "type": "critical_fact_confirmation" if pending_cands else "missing_information",
                "case_id": aggregate.case_id,
                "case_revision": aggregate.case_revision,
                "prompt": prompt_text,
                "pending_candidates": [c.model_dump(mode="json") for c in pending_cands],
                "next_question": next_q.model_dump(mode="json") if next_q else None,
            }
        )

        # On Command(resume=...), validate revision & confirm/correct/answer facts deterministically
        t_conf = time.perf_counter_ns()
        payload = dict(resume_data or {})
        resumed_rev = int(payload.get("expected_revision", aggregate.case_revision))
        if aggregate.case_revision != resumed_rev:
            raise RevisionConflictError(resumed_rev, aggregate.case_revision)

        manifest = self._case_service._active_manifest()
        changed_keys: list[str] = []
        confirmed_keys: list[str] = []
        corrected_keys: list[str] = []
        rejected_ids: list[str] = []
        last_ver_id: str | None = None
        trigger_reason = "langgraph_resume_evaluation"

        items_raw = payload.get("items") or []
        if items_raw:
            items = [CandidateConfirmationItem.model_validate(x) for x in items_raw]
            presented = payload.get("presented_candidate_ids")
            conf_result = VoiceConfirmationEngine.resolve_confirmations(
                pending_candidates=aggregate.pending_candidates,
                items=items,
                fact_schemas=manifest.fact_schemas,
                case_revision=aggregate.case_revision,
                expected_revision=resumed_rev,
                presented_candidate_ids=presented,
            )
            for upd in conf_result.fact_updates:
                schema = manifest.fact_schemas[upd.fact_key]
                upd_rec, new_ver, _ = BusinessContextManager.apply_fact_update(
                    case_id=aggregate.case_id,
                    existing_facts=aggregate.facts,
                    schema=schema,
                    update=upd,
                    record_as_conflict_if_different=False,
                )
                aggregate.facts[schema.fact_key] = upd_rec
                changed_keys.append(schema.fact_key)
                last_ver_id = new_ver.version_id
            confirmed_keys = conf_result.confirmed_fact_keys
            corrected_keys = conf_result.corrected_fact_keys
            rejected_ids = conf_result.rejected_candidate_ids
            trigger_reason = (
                f"langgraph_confirmed:{','.join(changed_keys)}"
                if changed_keys
                else "langgraph_candidates_rejected"
            )
        elif payload.get("fact_key"):
            fk = str(payload["fact_key"])
            schema = manifest.fact_schemas.get(fk)
            if schema is None:
                raise DomainValidationError(f"Unknown fact_key '{fk}'.")
            upd = FactUpdateInput(
                fact_key=fk,
                value=payload.get("value"),
                is_explicit_null=bool(payload.get("is_explicit_null", False)),
                source_evidence_ref=str(
                    payload.get("source_evidence_ref") or f"turn:{state['turn_id']}"
                ),
                source_type="user_text",
                correction_reason=payload.get("correction_reason"),
            )
            upd_rec, new_ver, _ = BusinessContextManager.apply_fact_update(
                case_id=aggregate.case_id,
                existing_facts=aggregate.facts,
                schema=schema,
                update=upd,
                record_as_conflict_if_different=False,
            )
            aggregate.facts[fk] = upd_rec
            changed_keys.append(fk)
            confirmed_keys.append(fk)
            last_ver_id = new_ver.version_id
            trigger_reason = f"langgraph_question_answered:{fk}"

        prev_rev = aggregate.case_revision
        aggregate.case_revision += 1
        aggregate.audit_logs.append(
            AuditEventRecord(
                case_id=aggregate.case_id,
                actor_user_id=principal.user_id,
                actor_role=principal.role.value,
                event_type="candidates_confirmed",
                action="langgraph_resume_confirmation",
                case_revision=aggregate.case_revision,
                detail={
                    "confirmed": confirmed_keys,
                    "corrected": corrected_keys,
                    "rejected": rejected_ids,
                },
            )
        )
        saved = self._repo.save_case_with_revision_check(
            aggregate,
            expected_revision=prev_rev,
            principal=principal,
        )
        conf_ms = round((time.perf_counter_ns() - t_conf) / 1_000_000.0, 3)

        return {
            "current_revision": saved.case_revision,
            "interrupted_for_confirmation": False,
            "confirmed_fact_keys": confirmed_keys,
            "corrected_fact_keys": corrected_keys,
            "rejected_candidate_ids": rejected_ids,
            "changed_keys": changed_keys,
            "last_version_id": last_ver_id,
            "trigger_reason": trigger_reason,
            "confirmation_latency_ms": conf_ms,
        }

    async def _node_retrieve_grounded_citations(self, state: RegReadyGraphState) -> dict[str, Any]:
        if state.get("replayed_turn") or state.get("recoverable_error"):
            return {}
        if state.get("trigger_reason") in {"security_screen_refusal", "official_approval_refused"}:
            return {
                "retrieved_citation_count": 0,
                "retrieved_citations": [],
                "retrieval_abstained": False,
                "retrieval_abstention_reason": None,
                "citation_suppressed": False,
                "source_conflict_warnings": [],
            }
        if self._knowledge_repo is None:
            return {
                "retrieved_citation_count": 0,
                "retrieved_citations": [],
                "retrieval_abstained": False,
                "retrieval_abstention_reason": None,
                "citation_suppressed": False,
                "source_conflict_warnings": [],
            }

        principal = self._principal_from_state(state)
        aggregate = self._repo.get_case(state["case_id"], principal=principal)
        manifest = self._case_service._active_manifest()
        env = (
            SourceEnvironmentClass.SYNTHETIC_DEV
            if aggregate.is_synthetic
            else SourceEnvironmentClass.OFFICIAL_PROD
        )
        flt = RetrievalQueryFilter(
            journey_code=aggregate.journey_id,
            environment_classification=env,
            reference_date=date.today(),
            top_k=15,
        )

        if supports_manifest(manifest) and aggregate.is_synthetic:
            # Rule provenance is an exact lookup, not a semantic search. The legacy
            # RAG fixture has a different identity and cannot prove these clauses.
            try:
                sources = [
                    source for source in self._knowledge_repo.list_sources(
                        environment=env, principal=principal
                    )
                    if source_matches_manifest(source, flt)
                ]
                items = (
                    verified_manifest_clauses(
                        source=sources[0],
                        chunks=self._knowledge_repo.list_clauses(
                            source_id=sources[0].source_id, principal=principal
                        ),
                        flt=flt,
                    )
                    if len(sources) == 1
                    else []
                )
            except Exception:
                logger.warning("Exact synthetic manifest source lookup failed safely")
                items = []
            rows = [
                {
                    "source_id": item.source.source_id,
                    "clause_id": item.chunk.clause_id,
                    "source_code": item.source.source_code,
                    "source_version": item.source.version_label,
                    "clause_ref": item.chunk.clause_ref,
                    "page_number": item.chunk.page_number,
                }
                for item in items
            ]
            return {
                "retrieved_citation_count": len(rows),
                "retrieved_citations": rows,
                "retrieval_abstained": not rows,
                "retrieval_abstention_reason": (
                    None if rows else "No verified active canonical manifest source passages."
                ),
                "citation_suppressed": False,
                "source_conflict_warnings": [],
            }

        # Build query cleanly from active clause references, pathway, and transcript
        clause_tokens = sorted(
            {r.clause_reference for r in manifest.rules if r.clause_reference}
        )
        raw_text = str(state.get("raw_transcript") or "").strip()
        pathway_hint = aggregate.evaluated_pathway or ""
        query_text = " ".join(
            p for p in [aggregate.journey_id, pathway_hint, raw_text, *clause_tokens] if p
        ).strip()

        query_vec: list[float] | None = None
        mode = RetrievalMode.KEYWORD_ONLY
        if self._llm._settings.is_llm_configured:
            try:
                embedder = ConfigurableEmbeddingAdapter(self._settings, self._llm)
                emb_res = await embedder.embed_texts(
                    texts=[query_text], task_type="RETRIEVAL_QUERY"
                )
                query_vec = emb_res.vector_for_text(query_text)
                mode = RetrievalMode.HYBRID
            except (ProviderUnconfiguredError, ExternalProviderError, Exception) as exc:
                logger.warning("Embedding lookup skipped in workflow retrieval: %s", exc)
                query_vec = None
                mode = RetrievalMode.KEYWORD_ONLY

        try:
            if (
                isinstance(self._knowledge_repo, PostgresKnowledgeRepository)
                and mode == RetrievalMode.HYBRID
            ):
                try:
                    retrieval = self._knowledge_repo.query_hybrid_sql(
                        query=query_text,
                        query_embedding=query_vec,
                        flt=flt,
                        principal=principal,
                    )
                except Exception:
                    sources = self._knowledge_repo.list_sources(
                        environment=env, principal=principal
                    )
                    chunks = self._knowledge_repo.list_clauses(principal=principal)
                    retrieval = LocalHybridRetriever.retrieve(
                        query=query_text,
                        sources=sources,
                        chunks=chunks,
                        query_embedding=query_vec,
                        flt=flt,
                        mode=mode,
                    )
            else:
                sources = self._knowledge_repo.list_sources(environment=env, principal=principal)
                chunks = self._knowledge_repo.list_clauses(principal=principal)
                retrieval = LocalHybridRetriever.retrieve(
                    query=query_text,
                    sources=sources,
                    chunks=chunks,
                    query_embedding=query_vec,
                    flt=flt,
                    mode=mode,
                )
        except Exception as exc:
            logger.warning("Knowledge retrieval failed safely (abstained): %s", exc)
            return {
                "retrieved_citation_count": 0,
                "retrieved_citations": [],
                "retrieval_abstained": True,
                "retrieval_abstention_reason": f"Knowledge retrieval failed: {exc}",
                "citation_suppressed": True,
                "source_conflict_warnings": [],
            }

        if retrieval.abstained or not retrieval.results:
            return {
                "retrieved_citation_count": 0,
                "retrieved_citations": [],
                "retrieval_abstained": True,
                "retrieval_abstention_reason": (
                    retrieval.abstention_reason
                    or "No active approved source passages matched the case journey."
                ),
                "citation_suppressed": False,
                "source_conflict_warnings": [],
            }

        # Validate every retrieved chunk through CitationGuard before attaching citations
        proposed_claims: list[CitationClaim] = []
        proposed_parts: list[str] = []
        for item in retrieval.results:
            excerpt = item.chunk.clause_text[:200].strip()
            if len(excerpt) < 4:
                continue
            proposed_parts.append(
                f"{item.source.source_code} ({item.source.version_label}) "
                f"[{item.chunk.clause_ref}] Page {item.chunk.page_number}: {excerpt}"
            )
            proposed_claims.append(
                CitationClaim(
                    claim_text=f"Clause {item.chunk.clause_ref}: {excerpt}",
                    classification=StatementClassification.EXACT_QUOTE,
                    source_id=item.source.source_id,
                    source_version=item.source.version_label,
                    page_number=item.chunk.page_number,
                    clause_ref=item.chunk.clause_ref,
                    supporting_span=excerpt,
                )
            )

        guard = CitationGuard.validate(
            proposed_explanation=" | ".join(proposed_parts),
            proposed_citations=proposed_claims,
            retrieved=retrieval.results,
            expected_env=env,
        )
        item_by_key = {
            (it.source.source_id, it.source.version_label, it.chunk.clause_ref): it
            for it in retrieval.results
        }
        verified_rows: list[dict[str, Any]] = []
        seen_keys: set[tuple[str, str, str]] = set()
        for valid in guard.valid_citations:
            key = (valid.source_id, valid.source_version, valid.clause_ref)
            if key in seen_keys:
                continue
            matched = item_by_key.get(key)
            if matched is None:
                continue
            seen_keys.add(key)
            verified_rows.append(
                {
                    "source_id": matched.source.source_id,
                    "clause_id": matched.chunk.clause_id,
                    "source_code": matched.source.source_code,
                    "source_version": matched.source.version_label,
                    "clause_ref": matched.chunk.clause_ref,
                    "page_number": matched.chunk.page_number,
                }
            )

        return {
            "retrieved_citation_count": len(verified_rows),
            "retrieved_citations": verified_rows,
            "retrieval_abstained": False,
            "retrieval_abstention_reason": None,
            "citation_suppressed": bool(guard.suppressed),
            "source_conflict_warnings": [
                w.description for w in guard.source_conflicts
            ],
        }

    async def _node_evaluate_deterministic_rules(
        self, state: RegReadyGraphState
    ) -> dict[str, Any]:
        if state.get("replayed_turn") or state.get("recoverable_error"):
            return {}
        if state.get("trigger_reason") in {"security_screen_refusal", "official_approval_refused"}:
            return {}

        principal = self._principal_from_state(state)
        t_rule = time.perf_counter_ns()
        aggregate = self._repo.get_case(state["case_id"], principal=principal)
        changed = list(state.get("changed_keys") or [])
        reason = str(state.get("trigger_reason") or "langgraph_evaluation")

        self._case_service._run_evaluation_pass(
            aggregate,
            principal=principal,
            trigger_reason=reason,
            trigger_fact_key=changed[0] if len(changed) == 1 else None,
            trigger_version_id=state.get("last_version_id"),
        )

        # Attach ONLY CitationGuard-validated retrieved citations (zero unversioned guessing)
        verified_rows = list(state.get("retrieved_citations") or [])
        conflict_warnings = list(state.get("source_conflict_warnings") or [])
        if self._knowledge_repo is not None and aggregate.packs:
            latest_pack = aggregate.packs[-1]
            needed_refs = {
                (item.source_reference, item.clause_reference)
                for item in latest_pack.requirement_ledger
                if item.applicability.value != "inapplicable" and item.clause_reference
            }
            matched_refs: set[tuple[str, str]] = set()
            manifest = self._case_service._active_manifest()
            seen_cite_keys: set[tuple[str, str, str]] = {
                (c.source_id, c.source_version, c.clause_ref)
                for c in latest_pack.cited_sources
            }
            for row in verified_rows:
                cref = str(row["clause_ref"])
                qualified_ref = (SYNTHETIC_SOURCE_REF, cref)
                if (
                    supports_manifest(manifest)
                    and aggregate.is_synthetic
                    and row.get("source_code") == MANIFEST_SOURCE_CODE
                    and row.get("source_version") == MANIFEST_SOURCE_VERSION
                    and row.get("source_id")
                    and row.get("clause_id")
                    and qualified_ref in needed_refs
                ):
                    matched_refs.add(qualified_ref)
                    ckey = (
                        str(row["source_id"]),
                        str(row["source_version"]),
                        cref,
                    )
                    if ckey not in seen_cite_keys:
                        seen_cite_keys.add(ckey)
                        latest_pack.cited_sources.append(
                            StructuredSourceCitation(
                                source_id=str(row["source_id"]),
                                clause_id=row.get("clause_id"),
                                source_code=str(row["source_code"]),
                                source_version=str(row["source_version"]),
                                clause_ref=cref,
                            )
                        )

            missing_clause_refs = sorted(
                f"{source_ref} / {clause_ref}"
                for source_ref, clause_ref in needed_refs - matched_refs
            )
            if conflict_warnings:
                for w in conflict_warnings:
                    msg = f"Source conflict warning: {w}"
                    if msg not in latest_pack.conditional_or_unmet_reasons:
                        latest_pack.conditional_or_unmet_reasons.append(msg)
                if latest_pack.readiness_outcome == ReadinessOutcome.READY_FOR_MOCK_PREPARATION:
                    latest_pack.readiness_outcome = ReadinessOutcome.HUMAN_CLARIFICATION_REQUIRED
                    latest_pack.pack_type = PackType.ESCALATION_DOSSIER
                    latest_pack.is_complete_mock_package = False
                    latest_pack.pack_version_label = (
                        f"v{latest_pack.version_no}-{PackType.ESCALATION_DOSSIER.value}"
                    )
                    latest_pack.recommended_next_action = (
                        "Active source passages contain conflicting thresholds; escalate "
                        "interpretation before preparing mock artifacts."
                    )
                    aggregate.status = "escalated"

            retrieval_abstained = bool(state.get("retrieval_abstained"))
            citation_suppressed = bool(state.get("citation_suppressed"))
            if retrieval_abstained or citation_suppressed or missing_clause_refs:
                gap_reason = (
                    state.get("retrieval_abstention_reason")
                    or (
                        "Missing approved active SourceVault citations for clause(s): "
                        f"{', '.join(missing_clause_refs)}"
                    )
                )
                if gap_reason not in latest_pack.conditional_or_unmet_reasons:
                    latest_pack.conditional_or_unmet_reasons.append(gap_reason)
                if latest_pack.readiness_outcome == ReadinessOutcome.READY_FOR_MOCK_PREPARATION:
                    latest_pack.readiness_outcome = ReadinessOutcome.NEEDS_CLARIFICATION
                    latest_pack.pack_type = PackType.READINESS_REPORT
                    latest_pack.is_complete_mock_package = False
                    latest_pack.pack_version_label = (
                        f"v{latest_pack.version_no}-{PackType.READINESS_REPORT.value}"
                    )
                    latest_pack.recommended_next_action = (
                        "Supporting approved source clauses are missing or abstained in "
                        "SourceVault; keep case unresolved for mock preparation until "
                        "permitted authoritative sources are ingested and active."
                    )
                    aggregate.status = "needs_clarification"

        rule_ms = round((time.perf_counter_ns() - t_rule) / 1_000_000.0, 3)
        saved = self._repo.save_case_with_revision_check(
            aggregate,
            expected_revision=aggregate.case_revision,
            principal=principal,
        )
        return {
            "current_revision": saved.case_revision,
            "rule_latency_ms": rule_ms,
        }

    async def _node_decide_next_step(self, state: RegReadyGraphState) -> dict[str, Any]:
        if state.get("replayed_turn") or state.get("recoverable_error"):
            return {}
        if state.get("trigger_reason") in {"security_screen_refusal", "official_approval_refused"}:
            return {"next_step": "end", "workflow_status": "completed"}

        principal = self._principal_from_state(state)
        aggregate = self._repo.get_case(state["case_id"], principal=principal)
        latest_pack = aggregate.packs[-1] if aggregate.packs else None
        next_q = (
            aggregate.latest_question_plan.next_question
            if aggregate.latest_question_plan
            else None
        )
        latest_delta = aggregate.delta_history[-1] if aggregate.delta_history else None
        lang = aggregate.preferred_language

        outcome = (
            latest_pack.readiness_outcome
            if latest_pack
            else ReadinessOutcome.NEEDS_CLARIFICATION
        )
        if outcome == ReadinessOutcome.HUMAN_CLARIFICATION_REQUIRED:
            wf_status = "escalated"
            next_step = "authority_bridge_escalation"
        elif outcome == ReadinessOutcome.CONFLICTING_EVIDENCE:
            wf_status = "conflicting_evidence"
            next_step = "resolve_conflict"
        elif outcome == ReadinessOutcome.MISSING_DOCUMENTS:
            wf_status = "awaiting_documents"
            next_step = "document_intake"
        elif outcome == ReadinessOutcome.READY_FOR_MOCK_PREPARATION:
            wf_status = "ready_for_mock_preparation"
            next_step = "generate_readiness_pdf"
        else:
            wf_status = "awaiting_clarification"
            next_step = "ask_minimum_question"

        if latest_pack is not None:
            resp_text = build_deterministic_turn_response(
                language_code=lang,
                evaluated_pathway=aggregate.evaluated_pathway,
                pack=latest_pack,
                next_question=next_q,
                delta=latest_delta,
            )
            p_tok, c_tok, t_tok = 0, 0, 0
            if state.get("verbalize_with_llm"):
                resp_text, p_tok, c_tok, t_tok, _ = await verbalize_with_bounded_llm(
                    llm_adapter=self._llm,
                    language_code=lang,
                    deterministic_fallback=resp_text,
                    evaluated_pathway=aggregate.evaluated_pathway,
                    readiness_outcome=latest_pack.readiness_outcome.value,
                    delta_changes=[
                        f"{c.requirement_code}:{c.previous_state}->{c.new_state}"
                        for c in (latest_delta.changes if latest_delta else [])
                    ],
                    next_question_text=(localize_question_prompt(next_q, lang) if next_q else None),
                )
        else:
            resp_text = localize_question_prompt(next_q, lang) if next_q else "Case evaluated."
            p_tok, c_tok, t_tok = 0, 0, 0

        return {
            "next_step": next_step,
            "workflow_status": wf_status,
            "response_text": resp_text,
            "response_language": lang,
            "prompt_tokens": int(state.get("prompt_tokens") or 0) + p_tok,
            "completion_tokens": int(state.get("completion_tokens") or 0) + c_tok,
            "total_tokens": int(state.get("total_tokens") or 0) + t_tok,
        }

    async def _node_persist_checkpoint(self, state: RegReadyGraphState) -> dict[str, Any]:
        if state.get("replayed_turn"):
            return {}
        return {
            "workflow_status": str(state.get("workflow_status") or "completed"),
        }

    # ------------------------------------------------------------------
    # Public Invocations
    # ------------------------------------------------------------------

    async def _try_tts(
        self,
        *,
        text: str,
        language_code: str,
        requested: bool,
    ) -> tuple[str, str | None, str | None, str | None, int | None]:
        if not requested or not text.strip():
            return "not_requested", None, None, None, None
        target_lang = language_code if language_code != "unknown" else "en-IN"
        try:
            tts_res = await self._speech.synthesize(text=text, language_code=target_lang)
            return (
                "succeeded",
                None,
                base64.b64encode(tts_res.audio_bytes).decode("ascii"),
                tts_res.mime_type,
                tts_res.latency_ms,
            )
        except (ProviderUnconfiguredError, ExternalProviderError, Exception) as exc:
            return "failed", getattr(exc, "message", str(exc)), None, None, None

    async def run_turn(
        self,
        *,
        case_id: str,
        principal: AuthPrincipal,
        expected_revision: int,
        channel: str,
        language_code: str,
        text_input: str | None = None,
        audio_bytes: bytes | None = None,
        audio_filename: str = "recording.wav",
        audio_mime_type: str = "audio/wav",
        declared_duration_seconds: float | None = None,
        stt_mode: str | None = None,
        idempotency_key: str | None = None,
        synthesize_reply: bool = False,
        verbalize_with_llm: bool = False,
    ) -> WorkflowStepResult:
        """Start or advance a case through the compiled LangGraph bounded workflow."""
        aggregate = self._repo.get_case(case_id, principal=principal)
        self._case_service._enforce_case_access(aggregate, principal, write=True)
        manifest = self._case_service._active_manifest()
        audio_sha256 = (
            hashlib.sha256(audio_bytes).hexdigest() if audio_bytes is not None else None
        )

        replayed, _, _ = self._case_service._check_idempotency(
            aggregate,
            scope="workflow_turn",
            idempotency_key=idempotency_key,
            payload=self._build_turn_idempotency_payload(
                channel=channel,
                language_code=language_code,
                text_input=text_input,
                audio_sha256=audio_sha256,
                stt_mode=stt_mode,
                synthesize_reply=synthesize_reply,
                verbalize_with_llm=verbalize_with_llm,
            ),
        )
        if replayed:
            cp_cur = self._checkpointer.inspect_latest_summary(
                case_id=case_id,
                principal=principal,
                current_case_revision=aggregate.case_revision,
                current_ruleset_version=manifest.ruleset_version,
            )
            active_cands = [
                c for c in aggregate.pending_candidates if c.confirmation_state == "unconfirmed"
            ]
            is_paused = bool(
                cp_cur
                and cp_cur.workflow_status == "awaiting_confirmation"
                and active_cands
            )
            return WorkflowStepResult(
                case=aggregate,
                workflow_status=cp_cur.workflow_status if cp_cur else aggregate.status,
                interrupted=is_paused,
                interrupt_payload=(
                    {"pending_candidates": [c.model_dump(mode="json") for c in active_cands]}
                    if is_paused
                    else None
                ),
                checkpoint=cp_cur,
                turn_record=(
                    aggregate.conversation_turns[-1]
                    if aggregate.conversation_turns
                    else None
                ),
                intent="replayed_turn",
                candidates=active_cands,
                response_text=(
                    format_readback_confirmation(active_cands, aggregate.preferred_language)
                    if is_paused
                    else "Idempotent workflow turn replay."
                ),
                response_language=aggregate.preferred_language,
                metrics=aggregate.processing_metrics[-1] if aggregate.processing_metrics else None,
            )

        turn_id = str(uuid.uuid4())
        if channel == "voice" and audio_bytes is not None:
            _TRANSIENT_AUDIO.put(
                turn_id,
                (audio_bytes, audio_filename, audio_mime_type, declared_duration_seconds, stt_mode),
            )

        cfg = self._run_config(
            case_id=case_id,
            principal=principal,
            case_revision=aggregate.case_revision,
            ruleset_version=manifest.ruleset_version,
            workflow_status="running",
        )
        init_state: RegReadyGraphState = {
            "case_id": case_id,
            "owner_user_id": principal.user_id,
            "app_role": principal.role.value,
            "expected_revision": expected_revision,
            "current_revision": aggregate.case_revision,
            "ruleset_version": manifest.ruleset_version,
            "turn_id": turn_id,
            "channel": channel,
            "language_code": language_code,
            "stt_mode": stt_mode,
            "idempotency_key": idempotency_key,
            "text_input": (text_input or "").strip(),
            "audio_present": audio_bytes is not None,
            "audio_sha256": audio_sha256,
            "synthesize_reply": synthesize_reply,
            "verbalize_with_llm": verbalize_with_llm,
        }
        try:
            raw_out = await self._graph.ainvoke(init_state, config=cfg)
        finally:
            _TRANSIENT_AUDIO.pop(turn_id)

        return await self._finalize_graph_result(
            case_id=case_id,
            principal=principal,
            raw_out=raw_out,
            synthesize_reply=synthesize_reply,
            ruleset_version=manifest.ruleset_version,
        )

    async def resume_workflow(
        self,
        *,
        case_id: str,
        principal: AuthPrincipal,
        expected_revision: int,
        items: list[CandidateConfirmationItem] | None = None,
        presented_candidate_ids: list[str] | None = None,
        fact_key: str | None = None,
        value: Any = None,
        is_explicit_null: bool = False,
        correction_reason: str | None = None,
        idempotency_key: str | None = None,
        synthesize_reply: bool = False,
        verbalize_with_llm: bool = False,
    ) -> WorkflowStepResult:
        """Resume an interrupted LangGraph workflow checkpoint cleanly."""
        aggregate = self._repo.get_case(case_id, principal=principal)
        self._case_service._enforce_case_access(aggregate, principal, write=True)
        manifest = self._case_service._active_manifest()

        # Idempotent resume check
        replayed, scoped_key, payload_hash = self._case_service._check_idempotency(
            aggregate,
            scope="workflow_resume",
            idempotency_key=idempotency_key,
            payload={
                "items": [i.model_dump() for i in (items or [])],
                "fact_key": fact_key,
                "value": value,
            },
        )
        if replayed:
            cp_sum = self._checkpointer.inspect_latest_summary(
                case_id=case_id,
                principal=principal,
                current_case_revision=aggregate.case_revision,
                current_ruleset_version=manifest.ruleset_version,
            )
            latest_pack = aggregate.packs[-1] if aggregate.packs else None
            next_q = (
                aggregate.latest_question_plan.next_question
                if aggregate.latest_question_plan
                else None
            )
            resp_text = (
                build_deterministic_turn_response(
                    language_code=aggregate.preferred_language,
                    evaluated_pathway=aggregate.evaluated_pathway,
                    pack=latest_pack,
                    next_question=next_q,
                    delta=aggregate.delta_history[-1] if aggregate.delta_history else None,
                )
                if latest_pack
                else "Idempotent workflow resume."
            )
            return WorkflowStepResult(
                case=aggregate,
                workflow_status=cp_sum.workflow_status if cp_sum else aggregate.status,
                interrupted=False,
                checkpoint=cp_sum,
                intent="replayed_resume",
                response_text=resp_text,
                response_language=aggregate.preferred_language,
                metrics=aggregate.processing_metrics[-1] if aggregate.processing_metrics else None,
            )

        cp_sum = self._checkpointer.inspect_latest_summary(
            case_id=case_id,
            principal=principal,
            current_case_revision=aggregate.case_revision,
            current_ruleset_version=manifest.ruleset_version,
        )
        if cp_sum is None:
            raise DomainValidationError(
                f"No resumable workflow checkpoint exists for case '{case_id}'.",
                code="missing_workflow_checkpoint",
            )
        if cp_sum.stale:
            raise DomainValidationError(
                cp_sum.stale_reason or "Workflow checkpoint is stale; start a new workflow turn.",
                code="stale_workflow_checkpoint",
            )
        if cp_sum.workflow_status not in {"awaiting_confirmation", "interrupted"}:
            raise DomainValidationError(
                "Workflow checkpoint is not awaiting confirmation/resume; "
                "start a new workflow turn.",
                code="checkpoint_not_resumable",
            )

        if aggregate.case_revision != expected_revision:
            raise RevisionConflictError(expected_revision, aggregate.case_revision)

        resume_payload = {
            "expected_revision": expected_revision,
            "items": [i.model_dump() for i in (items or [])],
            "presented_candidate_ids": presented_candidate_ids,
            "fact_key": fact_key,
            "value": value,
            "is_explicit_null": is_explicit_null,
            "correction_reason": correction_reason,
            "verbalize_with_llm": verbalize_with_llm,
        }
        cfg = self._run_config(
            case_id=case_id,
            principal=principal,
            case_revision=aggregate.case_revision,
            ruleset_version=manifest.ruleset_version,
            workflow_status="running",
        )
        raw_out = await self._graph.ainvoke(Command(resume=resume_payload), config=cfg)

        # Record idempotency key for resume cleanly
        if idempotency_key and scoped_key and payload_hash:
            latest_case = self._repo.get_case(case_id, principal=principal)
            latest_case.idempotency_keys_seen.append(idempotency_key)
            latest_case.idempotency_payloads[scoped_key] = payload_hash
            self._repo.save_case_with_revision_check(
                latest_case,
                expected_revision=latest_case.case_revision,
                principal=principal,
            )

        return await self._finalize_graph_result(
            case_id=case_id,
            principal=principal,
            raw_out=raw_out,
            synthesize_reply=synthesize_reply,
            ruleset_version=manifest.ruleset_version,
        )

    async def _finalize_graph_result(
        self,
        *,
        case_id: str,
        principal: AuthPrincipal,
        raw_out: dict[str, Any],
        synthesize_reply: bool,
        ruleset_version: str,
    ) -> WorkflowStepResult:
        saved_case = self._repo.get_case(case_id, principal=principal)
        interrupts = raw_out.get("__interrupt__") or []
        is_interrupted = bool(interrupts)
        interrupt_val: dict[str, Any] | None = None
        if interrupts:
            first_int = interrupts[0]
            val = getattr(first_int, "value", first_int)
            if isinstance(val, dict):
                interrupt_val = val

        cp_before = self._checkpointer.inspect_latest_summary(
            case_id=case_id,
            principal=principal,
            current_case_revision=saved_case.case_revision,
            current_ruleset_version=ruleset_version,
        )
        active_cands_pre = [
            c for c in saved_case.pending_candidates if c.confirmation_state == "unconfirmed"
        ]
        if raw_out.get("replayed_turn"):
            is_interrupted = bool(
                cp_before
                and cp_before.workflow_status == "awaiting_confirmation"
                and active_cands_pre
            )
            wf_status = (
                cp_before.workflow_status
                if cp_before is not None
                else str(saved_case.status)
            )
            cp_after = cp_before
        else:
            wf_status = (
                "awaiting_confirmation"
                if is_interrupted
                else str(raw_out.get("workflow_status") or saved_case.status)
            )
            if cp_before is not None:
                self._checkpointer.update_summary_metadata(
                    case_id=case_id,
                    principal=principal,
                    checkpoint_id=cp_before.checkpoint_id,
                    workflow_status=wf_status,
                    case_revision=saved_case.case_revision,
                    ruleset_version=ruleset_version,
                    recoverable_error=raw_out.get("recoverable_error"),
                )

            cp_after = self._checkpointer.inspect_latest_summary(
                case_id=case_id,
                principal=principal,
                current_case_revision=saved_case.case_revision,
                current_ruleset_version=ruleset_version,
            )
        resp_lang = str(raw_out.get("response_language") or saved_case.preferred_language)
        resp_text = str(
            (interrupt_val.get("prompt") if interrupt_val else None)
            or raw_out.get("response_text")
            or "Workflow step completed."
        )
        tts_status, tts_err, audio_b64, audio_mime, tts_ms = await self._try_tts(
            text=resp_text,
            language_code=resp_lang,
            requested=synthesize_reply,
        )

        metric = VoiceProcessingMetric(
            turn_id=str(raw_out.get("turn_id") or f"lg-{saved_case.case_revision}"),
            channel=str(raw_out.get("channel") or "langgraph"),
            stt_status=str(raw_out.get("stt_status") or "not_run"),
            llm_status=str(raw_out.get("llm_status") or "not_run"),
            tts_status=tts_status,
            stt_latency_ms=raw_out.get("stt_latency_ms"),
            llm_latency_ms=raw_out.get("llm_latency_ms"),
            confirmation_latency_ms=raw_out.get("confirmation_latency_ms"),
            db_latency_ms=raw_out.get("db_latency_ms"),
            rule_latency_ms=raw_out.get("rule_latency_ms"),
            tts_latency_ms=tts_ms,
            prompt_tokens=int(raw_out.get("prompt_tokens") or 0),
            completion_tokens=int(raw_out.get("completion_tokens") or 0),
            total_tokens=int(raw_out.get("total_tokens") or 0),
            provider_retry_count=int(raw_out.get("retry_count") or 0),
            stt_model=raw_out.get("stt_model"),
            llm_model=raw_out.get("llm_model"),
            tts_model=self._settings.sarvam_tts_model if tts_status == "succeeded" else None,
        )
        if not any(m.turn_id == metric.turn_id for m in saved_case.processing_metrics):
            saved_case.processing_metrics.append(metric)
            saved_case = self._repo.save_case_with_revision_check(
                saved_case,
                expected_revision=saved_case.case_revision,
                principal=principal,
            )

        active_cands = [
            c for c in saved_case.pending_candidates if c.confirmation_state == "unconfirmed"
        ]
        last_turn = saved_case.conversation_turns[-1] if saved_case.conversation_turns else None

        return WorkflowStepResult(
            case=saved_case,
            workflow_status=wf_status,
            interrupted=is_interrupted,
            interrupt_payload=interrupt_val,
            checkpoint=cp_after,
            turn_record=last_turn,
            intent=str(raw_out.get("intent") or "workflow_step"),
            candidates=active_cands,
            confirmed_fact_keys=list(raw_out.get("confirmed_fact_keys") or []),
            corrected_fact_keys=list(raw_out.get("corrected_fact_keys") or []),
            rejected_candidate_ids=list(raw_out.get("rejected_candidate_ids") or []),
            response_text=resp_text,
            response_language=resp_lang,
            tts_status=tts_status,
            tts_error=tts_err,
            audio_base64=audio_b64,
            audio_mime_type=audio_mime,
            recoverable_error=raw_out.get("recoverable_error"),
            metrics=metric,
        )

    def get_workflow_state(
        self,
        *,
        case_id: str,
        principal: AuthPrincipal,
    ) -> WorkflowStateResponse:
        """Inspect persisted workflow state, pending interrupts, and staleness for recovery."""
        aggregate = self._repo.get_case(case_id, principal=principal)
        self._case_service._enforce_case_access(aggregate, principal, write=False)
        manifest = self._case_service._active_manifest()
        cp = self._checkpointer.inspect_latest_summary(
            case_id=case_id,
            principal=principal,
            current_case_revision=aggregate.case_revision,
            current_ruleset_version=manifest.ruleset_version,
        )
        pending = [
            c for c in aggregate.pending_candidates if c.confirmation_state == "unconfirmed"
        ]
        next_q = (
            aggregate.latest_question_plan.next_question.model_dump(mode="json")
            if aggregate.latest_question_plan and aggregate.latest_question_plan.next_question
            else None
        )
        return WorkflowStateResponse(
            case_id=case_id,
            case_revision=aggregate.case_revision,
            ruleset_version=manifest.ruleset_version,
            has_checkpoint=cp is not None,
            checkpoint=cp,
            pending_candidates=pending,
            next_question=next_q,
        )


def audio_info_name(name: str) -> str:
    return name
