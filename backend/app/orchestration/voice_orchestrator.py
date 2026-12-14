"""Bounded 16-step voice and text conversation orchestrator for Phase 3."""

from __future__ import annotations

import base64
import time
import uuid

from pydantic import BaseModel, Field

from app.adapters.llm_adapter import ConfigurableLLMAdapter
from app.adapters.speech_adapter import SarvamSpeechAdapter
from app.core.config import Settings
from app.core.exceptions import (
    ExternalProviderError,
    ProviderUnconfiguredError,
    RevisionConflictError,
)
from app.core.security import AuthPrincipal
from app.modules.business_context import BusinessContextManager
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
from app.repositories import (
    AuditEventRecord,
    BusinessCaseAggregate,
    CaseRepository,
    VoiceProcessingMetric,
)
from app.services import DeterministicCaseService


class VoiceTurnResponse(BaseModel):
    """Unified output for voice or text turns with explicit stage status & optional audio."""

    case: BusinessCaseAggregate
    turn_record: SpeechEvidenceRecord
    intent: str
    candidates: list[CandidateFactRecord] = Field(default_factory=list)
    discarded_candidates: list[dict[str, str]] = Field(default_factory=list)
    requires_confirmation: bool = False
    response_text: str
    response_language: str
    tts_status: str = "not_requested"
    tts_error: str | None = None
    audio_base64: str | None = None
    audio_mime_type: str | None = None
    metrics: VoiceProcessingMetric


class ConfirmationTurnResponse(BaseModel):
    """Output after confirming/correcting/rejecting candidates + running PathDelta."""

    case: BusinessCaseAggregate
    confirmed_fact_keys: list[str] = Field(default_factory=list)
    corrected_fact_keys: list[str] = Field(default_factory=list)
    rejected_candidate_ids: list[str] = Field(default_factory=list)
    response_text: str
    response_language: str
    tts_status: str = "not_requested"
    tts_error: str | None = None
    audio_base64: str | None = None
    audio_mime_type: str | None = None
    metrics: VoiceProcessingMetric


class BoundedVoiceOrchestrator:
    """Deterministic orchestrator coordinating Sarvam STT/TTS, Gemini extraction, & PathDelta."""

    def __init__(
        self,
        *,
        repo: CaseRepository,
        settings: Settings,
        speech_adapter: SarvamSpeechAdapter,
        llm_adapter: ConfigurableLLMAdapter,
    ):
        self._repo = repo
        self._settings = settings
        self._speech = speech_adapter
        self._llm = llm_adapter
        self._case_service = DeterministicCaseService(repo=repo, settings=settings)

    async def _try_synthesize_audio(
        self,
        *,
        text: str,
        language_code: str,
        requested: bool,
    ) -> tuple[str, str | None, str | None, str | None, int | None]:
        """Attempt TTS independently so failure never rolls back valid case state."""
        if not requested:
            return "not_requested", None, None, None, None
        target_lang = language_code if language_code != "unknown" else "en-IN"
        try:
            tts_res = await self._speech.synthesize(text=text, language_code=target_lang)
            encoded = base64.b64encode(tts_res.audio_bytes).decode("ascii")
            return "succeeded", None, encoded, tts_res.mime_type, tts_res.latency_ms
        except (ProviderUnconfiguredError, ExternalProviderError, Exception) as exc:
            msg = getattr(exc, "message", str(exc))
            return "failed", msg, None, None, None

    async def process_voice_or_text_turn(
        self,
        *,
        case_id: str,
        principal: AuthPrincipal,
        expected_revision: int,
        channel: str,
        language_code: str,
        idempotency_key: str | None = None,
        text_input: str | None = None,
        audio_bytes: bytes | None = None,
        audio_filename: str = "recording.wav",
        audio_mime_type: str = "audio/wav",
        declared_duration_seconds: float | None = None,
        synthesize_reply: bool = False,
        stt_mode: str | None = None,
    ) -> VoiceTurnResponse:
        """Execute steps 1-8 of bounded turn flow (intake -> STT -> LLM extract -> candidates)."""
        started_e2e_ns = time.perf_counter_ns()
        db_get_start_ns = time.perf_counter_ns()
        aggregate = self._repo.get_case(case_id, principal=principal)
        db_get_ms = (time.perf_counter_ns() - db_get_start_ns) / 1_000_000.0
        self._case_service._enforce_case_access(aggregate, principal, write=True)

        replayed, scoped_key, payload_hash = self._case_service._check_idempotency(
            aggregate,
            scope="voice_or_text_turn",
            idempotency_key=idempotency_key,
            payload={
                "channel": channel,
                "language_code": language_code,
                "text_input": text_input or "",
                "audio_len": len(audio_bytes or b""),
            },
        )
        if replayed and aggregate.conversation_turns and aggregate.processing_metrics:
            last_turn = aggregate.conversation_turns[-1]
            last_metric = aggregate.processing_metrics[-1]
            active_cands = [
                c for c in aggregate.pending_candidates if c.source_turn_id == last_turn.turn_id
            ]
            fallback_msg = format_readback_confirmation(active_cands, aggregate.preferred_language)
            return VoiceTurnResponse(
                case=aggregate,
                turn_record=last_turn,
                intent="replayed_turn",
                candidates=active_cands,
                requires_confirmation=bool(active_cands),
                response_text=fallback_msg or "Idempotent turn replay.",
                response_language=aggregate.preferred_language,
                tts_status="not_requested",
                metrics=last_metric,
            )

        if aggregate.case_revision != expected_revision:
            raise RevisionConflictError(expected_revision, aggregate.case_revision)

        manifest = self._case_service._active_manifest()
        turn_id = str(uuid.uuid4())
        stt_status = "not_run"
        stt_latency_ms: int | None = None
        detected_lang: str | None = None
        lang_prob: float | None = None
        provider_req_id: str | None = None
        audio_duration: float | None = declared_duration_seconds
        provider_name = "text_fallback"
        provider_model = "text"

        stt_retry_count = 0
        if channel == "voice":
            assert audio_bytes is not None
            audio_info = validate_audio_upload(
                filename=audio_filename,
                mime_type=audio_mime_type,
                content=audio_bytes,
                settings=self._settings,
                declared_duration_seconds=declared_duration_seconds,
            )
            audio_duration = audio_info.duration_seconds
            suffix = f".{audio_info.format_name}"
            with ephemeral_audio_file(audio_bytes, suffix=suffix) as tmp_path:
                raw_audio = tmp_path.read_bytes()
                stt_res = await self._speech.transcribe(
                    raw_audio,
                    language_code,
                    mime_type=audio_info.normalized_mime,
                    filename=audio_info.safe_filename,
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
            # Ephemeral directory and file are deleted automatically upon exiting context
            raw_transcript = stt_res.transcript
            stt_status = "succeeded"
            stt_latency_ms = stt_res.latency_ms
            stt_retry_count = stt_res.retry_count
            detected_lang = stt_res.detected_language_code
            lang_prob = stt_res.language_detection_probability
            provider_req_id = stt_res.request_id
            provider_name = stt_res.provider
            provider_model = stt_res.model
        else:
            raw_transcript = (text_input or "").strip()

        # Next revision after persisting turn + candidates
        next_revision = aggregate.case_revision + 1
        turn_record = SpeechEvidenceRecord(
            turn_id=turn_id,
            case_id=case_id,
            case_revision=next_revision,
            channel=channel,
            provider_name=provider_name,
            provider_model=provider_model,
            requested_language=language_code,
            detected_language=detected_lang,
            language_detection_probability=lang_prob,
            raw_transcription=raw_transcript,
            audio_duration_seconds=audio_duration,
            processing_latency_ms=stt_latency_ms or 0,
            provider_request_id=provider_req_id,
            confidence_metadata=None,
            processing_status="completed",
        )

        pending_ids = [
            c.candidate_id
            for c in aggregate.pending_candidates
            if c.confirmation_state == "unconfirmed"
        ]

        llm_status = "not_run"
        extraction = await extract_candidate_facts_with_llm(
            llm_adapter=self._llm,
            manifest=manifest,
            transcript=raw_transcript,
            turn_id=turn_id,
            case_revision=next_revision,
            pending_candidate_ids=pending_ids,
        )
        llm_status = "succeeded" if extraction.llm_model else "screened"

        # Resolve target response language (honor explicit mid-session language switch if valid)
        resp_lang = aggregate.preferred_language
        if extraction.target_language_switch in {"en-IN", "hi-IN", "kn-IN"}:
            resp_lang = extraction.target_language_switch
            aggregate.preferred_language = resp_lang

        # Determine controlled response text
        if extraction.prompt_injection_flagged or (
            extraction.intent == UtteranceIntent.PROMPT_INJECTION_OR_OFFTOPIC
        ):
            response_text = PROMPT_INJECTION_REFUSAL_TEMPLATES.get(
                resp_lang, PROMPT_INJECTION_REFUSAL_TEMPLATES["en-IN"]
            )
            aggregate.audit_logs.append(
                AuditEventRecord(
                    case_id=case_id,
                    actor_user_id=principal.user_id,
                    actor_role=principal.role.value,
                    event_type="security_alert",
                    action="voice_prompt_injection_refused",
                    case_revision=next_revision,
                    detail={"turn_id": turn_id},
                )
            )
        elif extraction.intent == UtteranceIntent.REQUEST_OFFICIAL_APPROVAL:
            response_text = OFFICIAL_APPROVAL_REFUSAL_TEMPLATES.get(
                resp_lang, OFFICIAL_APPROVAL_REFUSAL_TEMPLATES["en-IN"]
            )
            aggregate.audit_logs.append(
                AuditEventRecord(
                    case_id=case_id,
                    actor_user_id=principal.user_id,
                    actor_role=principal.role.value,
                    event_type="security_boundary",
                    action="voice_official_approval_refused",
                    case_revision=next_revision,
                    detail={"turn_id": turn_id},
                )
            )
        elif extraction.candidates:
            response_text = format_readback_confirmation(extraction.candidates, resp_lang)
        elif aggregate.latest_question_plan and aggregate.latest_question_plan.next_question:
            response_text = localize_question_prompt(
                aggregate.latest_question_plan.next_question, resp_lang
            )
        else:
            response_text = (
                "No new business facts were extracted. Please state a fact value or use the "
                "Business facts editor."
            )

        # Mark any older unconfirmed candidates at earlier revisions stale so they cannot collide
        for old_c in aggregate.pending_candidates:
            if old_c.confirmation_state == "unconfirmed":
                old_c.confirmation_state = "stale"

        aggregate.conversation_turns.append(turn_record)
        aggregate.pending_candidates.extend(extraction.candidates)
        aggregate.case_revision = next_revision
        if idempotency_key and scoped_key and payload_hash:
            aggregate.idempotency_keys_seen.append(idempotency_key)
            aggregate.idempotency_payloads[scoped_key] = payload_hash

        aggregate.audit_logs.append(
            AuditEventRecord(
                case_id=case_id,
                actor_user_id=principal.user_id,
                actor_role=principal.role.value,
                event_type="voice_turn_processed",
                action=f"{channel}_{extraction.intent.value}",
                case_revision=next_revision,
                detail={
                    "turn_id": turn_id,
                    "candidate_count": len(extraction.candidates),
                    "discarded_count": len(extraction.discarded_candidates),
                },
            )
        )

        # Persist state BEFORE TTS so TTS failure never loses extracted candidates or turn history
        db_save_start_ns = time.perf_counter_ns()
        saved_case = self._repo.save_case_with_revision_check(
            aggregate,
            expected_revision=expected_revision,
            principal=principal,
        )
        db_latency_ms = round(
            db_get_ms + (time.perf_counter_ns() - db_save_start_ns) / 1_000_000.0, 3
        )

        tts_status, tts_error, audio_b64, audio_mime, tts_ms = await self._try_synthesize_audio(
            text=response_text,
            language_code=resp_lang,
            requested=synthesize_reply,
        )

        e2e_ms = round((time.perf_counter_ns() - started_e2e_ns) / 1_000_000.0, 3)
        metric = VoiceProcessingMetric(
            turn_id=turn_id,
            channel=channel,
            stt_status=stt_status,
            llm_status=llm_status,
            tts_status=tts_status,
            stt_latency_ms=stt_latency_ms,
            llm_latency_ms=extraction.latency_ms,
            db_latency_ms=db_latency_ms,
            tts_latency_ms=tts_ms,
            end_to_end_latency_ms=e2e_ms,
            prompt_tokens=extraction.prompt_tokens,
            completion_tokens=extraction.completion_tokens,
            total_tokens=extraction.total_tokens,
            provider_retry_count=stt_retry_count + getattr(self._llm, "_last_retry_count", 0),
            stt_model=provider_model if channel == "voice" else None,
            llm_model=extraction.llm_model,
            tts_model=self._settings.sarvam_tts_model if tts_status == "succeeded" else None,
        )
        saved_case.processing_metrics.append(metric)
        saved_case = self._repo.save_case_with_revision_check(
            saved_case,
            expected_revision=next_revision,
            principal=principal,
        )

        return VoiceTurnResponse(
            case=saved_case,
            turn_record=turn_record,
            intent=extraction.intent.value,
            candidates=extraction.candidates,
            discarded_candidates=extraction.discarded_candidates,
            requires_confirmation=bool(extraction.candidates),
            response_text=response_text,
            response_language=resp_lang,
            tts_status=tts_status,
            tts_error=tts_error,
            audio_base64=audio_b64,
            audio_mime_type=audio_mime,
            metrics=metric,
        )

    async def confirm_candidates_and_evaluate(
        self,
        *,
        case_id: str,
        principal: AuthPrincipal,
        expected_revision: int,
        items: list[CandidateConfirmationItem],
        presented_candidate_ids: list[str] | None = None,
        idempotency_key: str | None = None,
        synthesize_reply: bool = False,
        verbalize_with_llm: bool = False,
    ) -> ConfirmationTurnResponse:
        """Execute steps 9-16: confirm/correct -> BusinessContext -> PathDelta -> TTS."""
        started_e2e_ns = time.perf_counter_ns()
        db_get_start_ns = time.perf_counter_ns()
        aggregate = self._repo.get_case(case_id, principal=principal)
        db_get_ms = (time.perf_counter_ns() - db_get_start_ns) / 1_000_000.0
        self._case_service._enforce_case_access(aggregate, principal, write=True)

        replayed, scoped_key, payload_hash = self._case_service._check_idempotency(
            aggregate,
            scope="confirm_candidates",
            idempotency_key=idempotency_key,
            payload={
                "items": [i.model_dump() for i in items],
                "presented": presented_candidate_ids or [],
            },
        )
        if replayed:
            latest_pack = aggregate.packs[-1]
            next_q = (
                aggregate.latest_question_plan.next_question
                if aggregate.latest_question_plan
                else None
            )
            resp_text = build_deterministic_turn_response(
                language_code=aggregate.preferred_language,
                evaluated_pathway=aggregate.evaluated_pathway,
                pack=latest_pack,
                next_question=next_q,
                delta=aggregate.delta_history[-1] if aggregate.delta_history else None,
            )
            metric = (
                aggregate.processing_metrics[-1]
                if aggregate.processing_metrics
                else VoiceProcessingMetric(turn_id="replay", channel="text")
            )
            last_confirm = next(
                (
                    a
                    for a in reversed(aggregate.audit_logs)
                    if a.event_type == "candidates_confirmed"
                ),
                None,
            )
            detail = last_confirm.detail if last_confirm else {}
            return ConfirmationTurnResponse(
                case=aggregate,
                confirmed_fact_keys=list(detail.get("confirmed", [])),
                corrected_fact_keys=list(detail.get("corrected", [])),
                rejected_candidate_ids=list(detail.get("rejected", [])),
                response_text=resp_text,
                response_language=aggregate.preferred_language,
                tts_status="not_requested",
                metrics=metric,
            )

        manifest = self._case_service._active_manifest()
        confirm_started_ns = time.perf_counter_ns()
        conf_result = VoiceConfirmationEngine.resolve_confirmations(
            pending_candidates=aggregate.pending_candidates,
            items=items,
            fact_schemas=manifest.fact_schemas,
            case_revision=aggregate.case_revision,
            expected_revision=expected_revision,
            presented_candidate_ids=presented_candidate_ids,
        )

        # Apply validated updates into Business Context Manager atomically
        changed_keys: list[str] = []
        last_version_id: str | None = None
        for upd in conf_result.fact_updates:
            schema = manifest.fact_schemas[upd.fact_key]
            updated_rec, new_ver, _ = BusinessContextManager.apply_fact_update(
                case_id=case_id,
                existing_facts=aggregate.facts,
                schema=schema,
                update=upd,
                record_as_conflict_if_different=False,
            )
            aggregate.facts[schema.fact_key] = updated_rec
            changed_keys.append(schema.fact_key)
            last_version_id = new_ver.version_id

        aggregate.case_revision += 1
        if idempotency_key and scoped_key and payload_hash:
            aggregate.idempotency_keys_seen.append(idempotency_key)
            aggregate.idempotency_payloads[scoped_key] = payload_hash

        aggregate.audit_logs.append(
            AuditEventRecord(
                case_id=case_id,
                actor_user_id=principal.user_id,
                actor_role=principal.role.value,
                event_type="candidates_confirmed",
                action="voice_fact_confirmation",
                case_revision=aggregate.case_revision,
                detail={
                    "confirmed": conf_result.confirmed_fact_keys,
                    "corrected": conf_result.corrected_fact_keys,
                    "rejected": conf_result.rejected_candidate_ids,
                },
            )
        )
        confirmation_latency_ms = round(
            (time.perf_counter_ns() - confirm_started_ns) / 1_000_000.0, 3
        )

        rule_started_ns = time.perf_counter_ns()
        if changed_keys:
            # When multiple facts confirm together from one turn, pass None so PathDelta
            # recomputes the full dependency union rather than only the last confirmed key.
            self._case_service._run_evaluation_pass(
                aggregate,
                principal=principal,
                trigger_reason=f"voice_confirmed:{','.join(changed_keys)}",
                trigger_fact_key=changed_keys[0] if len(changed_keys) == 1 else None,
                trigger_version_id=last_version_id,
            )
        rule_latency_ms = round((time.perf_counter_ns() - rule_started_ns) / 1_000_000.0, 3)

        db_save_start_ns = time.perf_counter_ns()
        saved_case = self._repo.save_case_with_revision_check(
            aggregate,
            expected_revision=expected_revision,
            principal=principal,
        )
        db_latency_ms = round(
            db_get_ms + (time.perf_counter_ns() - db_save_start_ns) / 1_000_000.0, 3
        )

        latest_pack = saved_case.packs[-1]
        next_q = (
            saved_case.latest_question_plan.next_question
            if saved_case.latest_question_plan
            else None
        )
        latest_delta = saved_case.delta_history[-1] if saved_case.delta_history else None
        lang = saved_case.preferred_language

        response_text = build_deterministic_turn_response(
            language_code=lang,
            evaluated_pathway=saved_case.evaluated_pathway,
            pack=latest_pack,
            next_question=next_q,
            delta=latest_delta,
        )

        p_tok, c_tok, t_tok, llm_ms = 0, 0, 0, None
        if verbalize_with_llm:
            response_text, p_tok, c_tok, t_tok, llm_ms = await verbalize_with_bounded_llm(
                llm_adapter=self._llm,
                language_code=lang,
                deterministic_fallback=response_text,
                evaluated_pathway=saved_case.evaluated_pathway,
                readiness_outcome=latest_pack.readiness_outcome.value,
                delta_changes=[
                    f"{c.requirement_code}:{c.previous_state}->{c.new_state}"
                    for c in (latest_delta.changes if latest_delta else [])
                ],
                next_question_text=(localize_question_prompt(next_q, lang) if next_q else None),
            )

        # TTS runs AFTER persistence — if TTS fails, confirmed facts & PathDelta stay persisted!
        tts_status, tts_error, audio_b64, audio_mime, tts_ms = await self._try_synthesize_audio(
            text=response_text,
            language_code=lang,
            requested=synthesize_reply,
        )

        e2e_ms = round((time.perf_counter_ns() - started_e2e_ns) / 1_000_000.0, 3)
        metric = VoiceProcessingMetric(
            turn_id=f"confirm-{saved_case.case_revision}",
            channel="confirmation",
            llm_status="succeeded" if llm_ms is not None else "not_run",
            tts_status=tts_status,
            llm_latency_ms=llm_ms,
            confirmation_latency_ms=confirmation_latency_ms,
            db_latency_ms=db_latency_ms,
            rule_latency_ms=rule_latency_ms,
            tts_latency_ms=tts_ms,
            end_to_end_latency_ms=e2e_ms,
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            total_tokens=t_tok,
            provider_retry_count=getattr(self._llm, "_last_retry_count", 0)
            + getattr(self._speech, "_last_retry_count", 0),
            llm_model=self._settings.llm_model if llm_ms is not None else None,
            tts_model=self._settings.sarvam_tts_model if tts_status == "succeeded" else None,
        )
        saved_case.processing_metrics.append(metric)
        saved_case = self._repo.save_case_with_revision_check(
            saved_case,
            expected_revision=saved_case.case_revision,
            principal=principal,
        )

        return ConfirmationTurnResponse(
            case=saved_case,
            confirmed_fact_keys=conf_result.confirmed_fact_keys,
            corrected_fact_keys=conf_result.corrected_fact_keys,
            rejected_candidate_ids=conf_result.rejected_candidate_ids,
            response_text=response_text,
            response_language=lang,
            tts_status=tts_status,
            tts_error=tts_error,
            audio_base64=audio_b64,
            audio_mime_type=audio_mime,
            metrics=metric,
        )

    def switch_language(
        self,
        *,
        case_id: str,
        principal: AuthPrincipal,
        expected_revision: int,
        language_code: str,
    ) -> BusinessCaseAggregate:
        """Update case preferred language mid-session without altering confirmed facts."""
        aggregate = self._repo.get_case(case_id, principal=principal)
        self._case_service._enforce_case_access(aggregate, principal, write=True)
        if aggregate.case_revision != expected_revision:
            raise RevisionConflictError(expected_revision, aggregate.case_revision)

        aggregate.preferred_language = language_code
        aggregate.case_revision += 1
        # Update localized question plan language cleanly without re-mutating facts
        if aggregate.latest_question_plan and aggregate.latest_question_plan.next_question:
            aggregate.latest_question_plan.next_question.language_code = language_code
        aggregate.audit_logs.append(
            AuditEventRecord(
                case_id=case_id,
                actor_user_id=principal.user_id,
                actor_role=principal.role.value,
                event_type="language_switched",
                action=f"switch_to_{language_code}",
                case_revision=aggregate.case_revision,
                detail={"language_code": language_code},
            )
        )
        return self._repo.save_case_with_revision_check(
            aggregate,
            expected_revision=expected_revision,
            principal=principal,
        )
