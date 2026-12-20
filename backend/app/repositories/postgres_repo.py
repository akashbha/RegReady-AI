"""Least-privilege TLS PostgreSQL repository persisting full Phase 2 & 3 case aggregates."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from psycopg.types.json import Jsonb

from app.core.config import Settings
from app.core.exceptions import (
    DomainValidationError,
    NotFoundDomainError,
    RevisionConflictError,
    UnauthorizedActionError,
)
from app.core.security import AuthPrincipal, UserRole
from app.db import (
    least_privilege_rls_transaction,
    pooled_tls_connection,
)
from app.modules.authority_bridge import (
    EscalationActionType,
    EscalationDecisionRecord,
    EscalationDossierPacket,
    EscalationSummary,
    EscalationTriggerReason,
)
from app.modules.business_context import (
    BusinessFactRecord,
    BusinessFactVersion,
    ConfirmationStatus,
    FactContradiction,
    FactDataType,
    FactVerificationStatus,
)
from app.modules.doc_intel import DocumentExtractionRecord
from app.modules.evaluation_harness import EvaluationCaseOutcome, EvaluationRunRecord
from app.modules.evidence_graph import EvidenceGraphSnapshot
from app.modules.minimum_question import QuestionPlanResult
from app.modules.path_delta import (
    EvaluationSnapshot,
    EvidenceSubmissionRecord,
    PathDeltaSummary,
)
from app.modules.readiness_pack import (
    ReadinessPdfArtifactMeta,
    StructuredDecisionPack,
    StructuredSourceCitation,
)
from app.modules.vaani_engine import SpeechEvidenceRecord
from app.modules.vaani_engine.extraction import (
    CandidateExtractionStatus,
    CandidateFactRecord,
)
from app.repositories import (
    AuditEventRecord,
    BusinessCaseAggregate,
    CaseDocumentRecord,
    ReviewerQueueItem,
    VoiceProcessingMetric,
)

SYNTHETIC_RULESET_UUID = "00000000-0000-4000-8000-202600000001"


def _to_uuid(value: str) -> str:
    """Return canonical UUID string or deterministic uuid5 for non-UUID synthetic IDs."""
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"regready:{value}"))


def _optional_uuid(value: str | None) -> str | None:
    if not value:
        return None
    return _to_uuid(value)


def _require_principal(principal: AuthPrincipal | None) -> AuthPrincipal:
    if principal is None:
        raise UnauthorizedActionError(
            "Authenticated principal context is required for persistent repository access."
        )
    try:
        uuid.UUID(principal.user_id)
    except ValueError as exc:
        raise UnauthorizedActionError(
            "Persistent repository requires a UUID-formatted authenticated subject."
        ) from exc
    return principal


class PostgresCaseRepository:
    """PostgreSQL CaseRepository executing strictly as regready_app_runtime (NOBYPASSRLS)."""

    def __init__(self, settings: Settings):
        self._settings = settings

    @staticmethod
    def _ensure_self_profile(cur: Any, principal: AuthPrincipal) -> None:
        """Create default msme_applicant profile on first login under strict self-only RLS."""
        cur.execute("SELECT id FROM public.user_profiles WHERE id = %s", (principal.user_id,))
        if cur.fetchone() is None:
            display_name = f"user-{principal.user_id[:8]}"
            cur.execute(
                "INSERT INTO public.user_profiles (id, role, display_name, preferred_language) "
                "VALUES (%s, 'msme_applicant', %s, 'en-IN') ON CONFLICT (id) DO NOTHING",
                (principal.user_id, display_name),
            )

    def _sync_children(
        self,
        cur: Any,
        aggregate: BusinessCaseAggregate,
        principal: AuthPrincipal,
    ) -> None:
        case_uuid = _to_uuid(aggregate.case_id)

        # 1. Conversation turns (append-only, preserving external non-UUID turn IDs cleanly)
        cur.execute(
            "SELECT COALESCE(MAX(sequence_no), 0) AS max_seq "
            "FROM public.conversation_turns WHERE case_id = %s",
            (case_uuid,),
        )
        next_seq = int((cur.fetchone() or {}).get("max_seq") or 0) + 1
        cur.execute(
            "SELECT id, external_turn_id FROM public.conversation_turns WHERE case_id = %s",
            (case_uuid,),
        )
        existing_turn_ids = {str(r["id"]) for r in cur.fetchall()}
        for turn in aggregate.conversation_turns:
            turn_uuid = _to_uuid(turn.turn_id)
            if turn_uuid in existing_turn_ids:
                continue
            cur.execute(
                """
                INSERT INTO public.conversation_turns (
                    id, case_id, sequence_no, channel, input_language, raw_transcript,
                    edited_transcript, stt_provider, stt_latency_ms, prompt_injection_flagged,
                    created_by, provider_name, provider_model, detected_language,
                    language_detection_probability, normalized_transcription,
                    audio_duration_seconds, provider_request_id, confidence_metadata_json,
                    processing_status, external_turn_id, created_at
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, false, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s
                )
                ON CONFLICT (id) DO NOTHING
                """,
                (
                    turn_uuid,
                    case_uuid,
                    next_seq,
                    turn.channel,
                    turn.requested_language,
                    turn.raw_transcription or "(empty)",
                    turn.normalized_transcription,
                    turn.provider_name,
                    turn.processing_latency_ms,
                    principal.user_id,
                    turn.provider_name,
                    turn.provider_model,
                    turn.detected_language,
                    turn.language_detection_probability,
                    turn.normalized_transcription,
                    turn.audio_duration_seconds,
                    turn.provider_request_id,
                    Jsonb(turn.confidence_metadata) if turn.confidence_metadata else None,
                    turn.processing_status,
                    turn.turn_id,
                    turn.timestamp,
                ),
            )
            next_seq += 1
            existing_turn_ids.add(turn_uuid)

        # 2. Private Storage case document metadata FIRST (so evidence/facts FKs can link)
        cur.execute("SELECT id FROM public.documents WHERE case_id = %s", (case_uuid,))
        existing_doc_ids = {str(r["id"]) for r in cur.fetchall()}
        cur.execute(
            """
            SELECT EXISTS (
                SELECT 1 FROM information_schema.tables
                WHERE table_schema = 'public' AND table_name = 'readiness_pack_source_citations'
            ) AS has_stage_c
            """
        )
        has_stage_c_schema = bool((cur.fetchone() or {}).get("has_stage_c"))

        for doc in aggregate.documents:
            doc_uuid = _to_uuid(doc.document_id)
            if doc_uuid in existing_doc_ids:
                if has_stage_c_schema:
                    cur.execute(
                        """
                        UPDATE public.documents
                        SET intake_status = %s,
                            rejection_reason = %s,
                            page_count = COALESCE(%s, page_count),
                            image_width = COALESCE(%s, image_width),
                            image_height = COALESCE(%s, image_height),
                            is_scanned = %s
                        WHERE id = %s AND case_id = %s
                        """,
                        (
                            doc.intake_status,
                            doc.rejection_reason,
                            doc.page_count,
                            doc.image_width,
                            doc.image_height,
                            bool(doc.is_scanned),
                            doc_uuid,
                            case_uuid,
                        ),
                    )
                continue
            if has_stage_c_schema:
                cur.execute(
                    """
                    INSERT INTO public.documents (
                        id, case_id, uploaded_by, document_type, original_filename,
                        mime_type, file_size_bytes, storage_bucket, storage_object_path,
                        sha256_hash, intake_status, rejection_reason,
                        page_count, image_width, image_height, is_scanned, created_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO NOTHING
                    """,
                    (
                        doc_uuid,
                        case_uuid,
                        _to_uuid(doc.uploaded_by),
                        doc.document_type,
                        doc.original_filename,
                        doc.mime_type,
                        doc.file_size_bytes,
                        doc.storage_bucket,
                        doc.storage_object_path,
                        doc.sha256_hash,
                        doc.intake_status,
                        doc.rejection_reason,
                        doc.page_count,
                        doc.image_width,
                        doc.image_height,
                        bool(doc.is_scanned),
                        doc.created_at,
                    ),
                )
            else:
                cur.execute(
                    """
                    INSERT INTO public.documents (
                        id, case_id, uploaded_by, document_type, original_filename,
                        mime_type, file_size_bytes, storage_bucket, storage_object_path,
                        sha256_hash, intake_status, rejection_reason, created_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO NOTHING
                    """,
                    (
                        doc_uuid,
                        case_uuid,
                        _to_uuid(doc.uploaded_by),
                        doc.document_type,
                        doc.original_filename,
                        doc.mime_type,
                        doc.file_size_bytes,
                        doc.storage_bucket,
                        doc.storage_object_path,
                        doc.sha256_hash,
                        doc.intake_status,
                        doc.rejection_reason,
                        doc.created_at,
                    ),
                )
            existing_doc_ids.add(doc_uuid)

        # 2b. Evidence submissions (validate ownership & resolve storage_document_id cleanly)
        for ev in aggregate.evidence_items:
            if ev.case_id != aggregate.case_id:
                raise DomainValidationError(
                    f"Evidence record '{ev.evidence_id}' belongs to a different case.",
                    code="cross_case_evidence_reference",
                )
            raw_storage_id = ev.storage_document_id
            if raw_storage_id is None:
                cand_doc_uuid = _to_uuid(ev.evidence_id)
                if cand_doc_uuid in existing_doc_ids:
                    raw_storage_id = cand_doc_uuid
            if raw_storage_id is not None and _to_uuid(raw_storage_id) not in existing_doc_ids:
                raise DomainValidationError(
                    f"Evidence '{ev.evidence_id}' references document '{raw_storage_id}' "
                    "which does not exist on this case.",
                    code="cross_case_or_missing_document_reference",
                )
            storage_doc_fk = _optional_uuid(raw_storage_id)
            cur.execute(
                """
                INSERT INTO public.case_evidence_submissions (
                    id, case_id, evidence_key, evidence_type, title, status,
                    storage_document_id, created_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (case_id, evidence_key) DO UPDATE SET
                    evidence_type = EXCLUDED.evidence_type,
                    title = EXCLUDED.title,
                    status = EXCLUDED.status,
                    storage_document_id = COALESCE(
                        public.case_evidence_submissions.storage_document_id,
                        EXCLUDED.storage_document_id
                    )
                """,
                (
                    _to_uuid(f"ev:{case_uuid}:{ev.evidence_id}"),
                    case_uuid,
                    ev.evidence_id,
                    ev.evidence_type,
                    ev.title,
                    ev.status,
                    storage_doc_fk,
                    ev.created_at,
                ),
            )

        if has_stage_c_schema:
            for ext in aggregate.document_extractions:
                ext_uuid = _to_uuid(ext.extraction_id)
                source_facts_payload = ext.source_facts or [
                    {
                        "field_id": ef.field_id,
                        "raw_text": ef.raw_text,
                        "normalized_value": ef.normalized_value,
                        "minor_units_paise": ef.minor_units_paise,
                        "page_number": ef.page_number,
                        "bounding_box": ef.bounding_box,
                        "extraction_note": ef.extraction_note,
                    }
                    for ef in ext.extracted_fields
                ]
                page_numbers_payload = ext.page_numbers or (
                    sorted({ef.page_number for ef in ext.extracted_fields})
                    or list(range(1, ext.quality.page_count + 1))
                )
                bounding_boxes_payload = ext.bounding_boxes or [
                    {
                        "field_id": ef.field_id,
                        "page_number": ef.page_number,
                        "bounding_box": ef.bounding_box,
                    }
                    for ef in ext.extracted_fields
                    if ef.bounding_box is not None
                ]
                cur.execute(
                    """
                    INSERT INTO public.document_extractions (
                        id, document_id, case_id, extractor_provider, extracted_text,
                        extracted_fields_json, validation_errors_json, ocr_backend_used,
                        quality_warnings_json, discrepancies_json, prompt_injection_flagged,
                        source_facts_json, page_numbers_json, bounding_boxes_json,
                        confidence_notes, reviewed_status, reviewed_by, created_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO UPDATE SET
                        reviewed_status = EXCLUDED.reviewed_status,
                        reviewed_by = EXCLUDED.reviewed_by,
                        confidence_notes = COALESCE(
                            EXCLUDED.confidence_notes,
                            public.document_extractions.confidence_notes
                        )
                    """,
                    (
                        ext_uuid,
                        _to_uuid(ext.document_id),
                        case_uuid,
                        ext.extractor_provider,
                        ext.extracted_text,
                        Jsonb([ef.model_dump(mode="json") for ef in ext.extracted_fields]),
                        Jsonb(ext.validation_errors),
                        ext.quality.ocr_backend_used,
                        Jsonb(ext.quality.quality_warnings),
                        Jsonb([d.model_dump(mode="json") for d in ext.discrepancies]),
                        ext.prompt_injection_flagged,
                        Jsonb(source_facts_payload),
                        Jsonb(page_numbers_payload),
                        Jsonb(bounding_boxes_payload),
                        ext.confidence_notes,
                        ext.reviewed_status,
                        _optional_uuid(ext.reviewed_by),
                        ext.created_at,
                    ),
                )

        # 3. Business facts + strictly append-only business_fact_versions + contradictions
        cur.execute(
            "SELECT id FROM public.business_fact_versions WHERE case_id = %s",
            (case_uuid,),
        )
        existing_version_ids = {str(r["id"]) for r in cur.fetchall()}

        evidence_doc_map: dict[str, str] = {}
        for ev in aggregate.evidence_items:
            if ev.storage_document_id is not None:
                evidence_doc_map[ev.evidence_id] = ev.storage_document_id
            elif _to_uuid(ev.evidence_id) in existing_doc_ids:
                evidence_doc_map[ev.evidence_id] = _to_uuid(ev.evidence_id)

        for fact in aggregate.facts.values():
            fact_uuid = _to_uuid(fact.fact_id)
            cur.execute(
                """
                INSERT INTO public.business_facts (
                    id, case_id, fact_key, data_type, current_version_id,
                    is_decision_critical, verification_status, created_at, updated_at
                )
                VALUES (
                    %s, %s, %s, %s, NULL, %s, %s, timezone('utc', now()), timezone('utc', now())
                )
                ON CONFLICT (case_id, fact_key) DO UPDATE SET
                    data_type = EXCLUDED.data_type,
                    is_decision_critical = EXCLUDED.is_decision_critical,
                    verification_status = EXCLUDED.verification_status,
                    updated_at = timezone('utc', now())
                RETURNING id
                """,
                (
                    fact_uuid,
                    case_uuid,
                    fact.fact_key,
                    fact.data_type.value,
                    fact.is_decision_critical,
                    fact.verification_status.value,
                ),
            )
            db_fact_id = str((cur.fetchone() or {})["id"])

            for ver in fact.versions:
                ver_uuid = _to_uuid(ver.version_id)
                if ver_uuid in existing_version_ids:
                    continue
                turn_fk = None
                if ver.source_evidence_ref.startswith("turn:"):
                    cand_tid = _to_uuid(ver.source_evidence_ref.split("turn:", 1)[1])
                    if cand_tid in existing_turn_ids:
                        turn_fk = cand_tid
                doc_fk = None
                if ver.source_document_id is not None:
                    cand_did = _to_uuid(ver.source_document_id)
                    if cand_did not in existing_doc_ids:
                        raise DomainValidationError(
                            f"Fact version '{ver.fact_key}' references document "
                            f"'{ver.source_document_id}' which does not belong to this case.",
                            code="cross_case_or_missing_document_reference",
                        )
                    doc_fk = cand_did
                elif ver.source_evidence_ref.startswith("doc:"):
                    ref_ev_id = ver.source_evidence_ref.removeprefix("doc:")
                    mapped_doc_id = evidence_doc_map.get(ref_ev_id)
                    if mapped_doc_id is not None:
                        cand_did = _to_uuid(mapped_doc_id)
                        if cand_did not in existing_doc_ids:
                            raise DomainValidationError(
                                f"Evidence '{ref_ev_id}' resolves to document '{mapped_doc_id}' "
                                "outside this case.",
                                code="cross_case_or_missing_document_reference",
                            )
                        doc_fk = cand_did

                cur.execute(
                    """
                    INSERT INTO public.business_fact_versions (
                        id, fact_id, case_id, version_no, fact_value_json, raw_value_json,
                        minor_units_paise, units, currency, is_explicit_null,
                        source_evidence_ref, source_document_id, value_type, source_type,
                        source_turn_id, verification_status, confirmation_status,
                        is_decision_critical, superseded_by_version_id, change_reason,
                        idempotency_key, created_at
                    )
                    VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s, %s, %s, %s
                    )
                    ON CONFLICT (id) DO NOTHING
                    """,
                    (
                        ver_uuid,
                        db_fact_id,
                        case_uuid,
                        ver.version_no,
                        Jsonb({"value": ver.normalized_value}),
                        Jsonb({"value": ver.raw_value}),
                        ver.minor_units_paise,
                        ver.units,
                        ver.currency,
                        ver.is_explicit_null,
                        ver.source_evidence_ref,
                        doc_fk,
                        ver.data_type.value,
                        ver.source_type,
                        turn_fk,
                        ver.verification_status.value,
                        ver.confirmation_status.value,
                        ver.is_decision_critical,
                        _optional_uuid(ver.superseded_version_id),
                        ver.correction_reason,
                        ver.idempotency_key,
                        ver.timestamp,
                    ),
                )
                existing_version_ids.add(ver_uuid)

            if fact.current_version_id:
                cur.execute(
                    "UPDATE public.business_facts SET current_version_id = %s "
                    "WHERE id = %s AND case_id = %s",
                    (_to_uuid(fact.current_version_id), db_fact_id, case_uuid),
                )

            for con in fact.open_contradictions:
                con_uuid = _to_uuid(con.contradiction_id)
                cur.execute(
                    """
                    INSERT INTO public.fact_contradictions (
                        id, case_id, fact_key, version_a_id, version_b_id,
                        conflict_description, resolution_status, resolved_at, created_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO UPDATE SET
                        resolution_status = EXCLUDED.resolution_status,
                        resolved_at = EXCLUDED.resolved_at
                    """,
                    (
                        con_uuid,
                        case_uuid,
                        con.fact_key,
                        _to_uuid(con.version_a_id),
                        _to_uuid(con.version_b_id),
                        con.conflict_description,
                        con.resolution_status,
                        con.resolved_at,
                        con.created_at,
                    ),
                )

        # 4–8. Deterministic rule executions, ledger, readiness packs, deltas & graph edges
        self._sync_deterministic_outputs(
            cur,
            aggregate,
            has_stage_c_schema=has_stage_c_schema,
            existing_version_ids=existing_version_ids,
        )

        # 9. Escalation cases & append-only decisions (owner only updates when returned_to_user)
        has_phase6_schema = self._has_phase6_schema(cur)
        self._sync_escalations_and_decisions(
            cur,
            aggregate,
            principal,
            has_phase6_schema=has_phase6_schema,
        )

        # 10. Pending/resolved voice candidate facts
        for cand in aggregate.pending_candidates:
            t_fk = _to_uuid(cand.source_turn_id)
            cur.execute(
                """
                INSERT INTO public.case_candidate_facts (
                    id, case_id, source_turn_id, field_id, raw_extracted_value,
                    normalized_value_json, minor_units_paise, value_type, currency,
                    units, transcript_evidence_span, extraction_status,
                    ambiguity_flags_json, correction_target, requires_confirmation,
                    clarification_reason, source_case_revision, confirmation_state, created_at
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                )
                ON CONFLICT (id) DO UPDATE SET
                    extraction_status = EXCLUDED.extraction_status,
                    confirmation_state = EXCLUDED.confirmation_state
                """,
                (
                    _to_uuid(cand.candidate_id),
                    case_uuid,
                    t_fk if t_fk in existing_turn_ids else None,
                    cand.field_id,
                    cand.raw_extracted_value,
                    Jsonb({"value": cand.normalized_value}),
                    cand.minor_units_paise,
                    cand.value_type.value,
                    cand.currency,
                    cand.units,
                    cand.transcript_evidence_span,
                    cand.extraction_status.value,
                    Jsonb(cand.ambiguity_flags),
                    cand.correction_target,
                    cand.requires_confirmation,
                    cand.clarification_reason,
                    cand.source_case_revision,
                    cand.confirmation_state,
                    cand.created_at,
                ),
            )

        # 11. Voice processing metrics (append-only)
        cur.execute(
            "SELECT id FROM public.voice_processing_metrics WHERE case_id = %s",
            (case_uuid,),
        )
        existing_metric_ids = {str(r["id"]) for r in cur.fetchall()}
        for metric in aggregate.processing_metrics:
            m_uuid = _to_uuid(metric.metric_id)
            if m_uuid in existing_metric_ids:
                continue
            if has_stage_c_schema:
                cur.execute(
                    """
                    INSERT INTO public.voice_processing_metrics (
                        id, case_id, turn_id, channel, stt_status, llm_status, tts_status,
                        stt_latency_ms, llm_latency_ms, confirmation_latency_ms, db_latency_ms,
                        rule_latency_ms, tts_latency_ms, end_to_end_latency_ms,
                        provider_retry_count, prompt_tokens, completion_tokens, total_tokens,
                        stt_model, llm_model, tts_model, created_at
                    )
                    VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                    )
                    ON CONFLICT (id) DO NOTHING
                    """,
                    (
                        m_uuid,
                        case_uuid,
                        metric.turn_id,
                        metric.channel,
                        metric.stt_status,
                        metric.llm_status,
                        metric.tts_status,
                        metric.stt_latency_ms,
                        metric.llm_latency_ms,
                        metric.confirmation_latency_ms,
                        metric.db_latency_ms,
                        metric.rule_latency_ms,
                        metric.tts_latency_ms,
                        metric.end_to_end_latency_ms,
                        metric.provider_retry_count,
                        metric.prompt_tokens,
                        metric.completion_tokens,
                        metric.total_tokens,
                        metric.stt_model,
                        metric.llm_model,
                        metric.tts_model,
                        metric.created_at,
                    ),
                )
            else:
                cur.execute(
                    """
                    INSERT INTO public.voice_processing_metrics (
                        id, case_id, turn_id, channel, stt_status, llm_status, tts_status,
                        stt_latency_ms, llm_latency_ms, rule_latency_ms, tts_latency_ms,
                        end_to_end_latency_ms, prompt_tokens, completion_tokens, total_tokens,
                        stt_model, llm_model, tts_model, created_at
                    )
                    VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                    )
                    ON CONFLICT (id) DO NOTHING
                    """,
                    (
                        m_uuid,
                        case_uuid,
                        metric.turn_id,
                        metric.channel,
                        metric.stt_status,
                        metric.llm_status,
                        metric.tts_status,
                        round(metric.stt_latency_ms) if metric.stt_latency_ms is not None else None,
                        round(metric.llm_latency_ms) if metric.llm_latency_ms is not None else None,
                        round(metric.rule_latency_ms)
                        if metric.rule_latency_ms is not None
                        else None,
                        round(metric.tts_latency_ms) if metric.tts_latency_ms is not None else None,
                        (
                            round(metric.end_to_end_latency_ms)
                            if metric.end_to_end_latency_ms is not None
                            else None
                        ),
                        metric.prompt_tokens,
                        metric.completion_tokens,
                        metric.total_tokens,
                        metric.stt_model,
                        metric.llm_model,
                        metric.tts_model,
                        metric.created_at,
                    ),
                )
            existing_metric_ids.add(m_uuid)

        # 12. Append-only audit logs (insert strictly new audit events only)
        self._sync_audit_logs(cur, aggregate, actor=principal)

    @staticmethod
    def _has_phase6_schema(cur: Any) -> bool:
        cur.execute(
            """
            SELECT EXISTS (
                SELECT 1 FROM information_schema.tables
                WHERE table_schema = 'public'
                  AND table_name = 'escalation_decisions'
            ) AS has_phase6
            """
        )
        return bool((cur.fetchone() or {}).get("has_phase6"))

    def _sync_audit_logs(
        self,
        cur: Any,
        aggregate: BusinessCaseAggregate,
        *,
        actor: AuthPrincipal,
    ) -> None:
        case_uuid = _to_uuid(aggregate.case_id)
        cur.execute("SELECT id FROM public.audit_logs WHERE case_id = %s", (case_uuid,))
        existing_audit_ids = {str(r["id"]) for r in cur.fetchall()}
        for ev_log in aggregate.audit_logs:
            a_uuid = _to_uuid(ev_log.audit_id)
            if a_uuid in existing_audit_ids:
                continue
            cur.execute(
                """
                INSERT INTO public.audit_logs (
                    id, actor_user_id, actor_role, case_id, event_type, entity_type,
                    entity_id, action, after_state_json, case_revision, created_at
                )
                VALUES (%s, %s, %s, %s, %s, 'business_case', %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO NOTHING
                """,
                (
                    a_uuid,
                    _to_uuid(ev_log.actor_user_id or actor.user_id),
                    ev_log.actor_role,
                    case_uuid,
                    ev_log.event_type,
                    case_uuid,
                    ev_log.action,
                    Jsonb(ev_log.detail),
                    ev_log.case_revision,
                    ev_log.created_at,
                ),
            )
            existing_audit_ids.add(a_uuid)

    def _sync_document_extraction_dispositions(
        self,
        cur: Any,
        aggregate: BusinessCaseAggregate,
    ) -> None:
        case_uuid = _to_uuid(aggregate.case_id)
        cur.execute(
            "SELECT id, reviewed_status, reviewed_by, confidence_notes "
            "FROM public.document_extractions WHERE case_id = %s",
            (case_uuid,),
        )
        existing_exts = {str(r["id"]): dict(r) for r in cur.fetchall()}
        for ext in aggregate.document_extractions:
            ex_uuid = _to_uuid(ext.extraction_id)
            old_r = existing_exts.get(ex_uuid)
            if old_r is None:
                continue
            new_rev_by = _optional_uuid(ext.reviewed_by)
            old_rev_by = str(old_r["reviewed_by"]) if old_r.get("reviewed_by") else None
            if (
                str(old_r.get("reviewed_status") or "") == ext.reviewed_status
                and old_rev_by == new_rev_by
                and (old_r.get("confidence_notes") or None) == (ext.confidence_notes or None)
            ):
                continue
            cur.execute(
                """
                UPDATE public.document_extractions
                SET reviewed_status = %s,
                    reviewed_by = %s,
                    confidence_notes = %s
                WHERE id = %s AND case_id = %s
                """,
                (
                    ext.reviewed_status,
                    new_rev_by,
                    ext.confidence_notes,
                    ex_uuid,
                    case_uuid,
                ),
            )

    def _sync_deterministic_outputs(
        self,
        cur: Any,
        aggregate: BusinessCaseAggregate,
        *,
        has_stage_c_schema: bool,
        existing_version_ids: set[str] | None = None,
    ) -> None:
        case_uuid = _to_uuid(aggregate.case_id)
        if existing_version_ids is None:
            cur.execute(
                "SELECT id FROM public.business_fact_versions WHERE case_id = %s",
                (case_uuid,),
            )
            existing_version_ids = {str(r["id"]) for r in cur.fetchall()}

        # 4. Rule executions (chronological INSERT-ONLY so path_delta FKs always resolve)
        cur.execute(
            "SELECT id FROM public.rule_executions WHERE case_id = %s",
            (case_uuid,),
        )
        existing_exec_ids = {str(r["id"]) for r in cur.fetchall()}
        fact_snapshot_json = {
            fk: {
                "val": fv.current_version().normalized_value if fv.current_version() else None,
                "status": fv.verification_status.value,
            }
            for fk, fv in aggregate.facts.items()
        }
        for snap in aggregate.evaluation_history:
            exec_uuid = _to_uuid(snap.execution_id)
            if exec_uuid in existing_exec_ids:
                continue
            cur.execute(
                """
                INSERT INTO public.rule_executions (
                    id, case_id, ruleset_id, trigger_reason, input_fact_snapshot_json,
                    rule_id_list_json, outcome_summary_json, case_revision, evaluation_mode,
                    executed_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO NOTHING
                """,
                (
                    exec_uuid,
                    case_uuid,
                    SYNTHETIC_RULESET_UUID,
                    snap.delta.trigger_reason if snap.delta else "evaluation",
                    Jsonb(fact_snapshot_json),
                    Jsonb(list(snap.rule_results.keys())),
                    Jsonb(snap.model_dump(mode="json")),
                    snap.case_revision,
                    snap.evaluation_mode,
                    snap.executed_at,
                ),
            )
            existing_exec_ids.add(exec_uuid)

        # 5. Regulatory State Ledger (latest evaluation snapshot)
        if aggregate.latest_evaluation:
            exec_fk = _to_uuid(aggregate.latest_evaluation.execution_id)
            for item in aggregate.latest_evaluation.ledger_items:
                cur.execute(
                    """
                    INSERT INTO public.regulatory_state_ledger (
                        case_id, requirement_code, title, applicability, fulfilment_status,
                        depends_on_facts_json, citation_clause_ids_json, last_rule_execution_id,
                        rationale, case_revision, source_reference, clause_reference,
                        evidence_references_json, updated_at
                    )
                    VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        timezone('utc', now())
                    )
                    ON CONFLICT (case_id, requirement_code) DO UPDATE SET
                        title = EXCLUDED.title,
                        applicability = EXCLUDED.applicability,
                        fulfilment_status = EXCLUDED.fulfilment_status,
                        depends_on_facts_json = EXCLUDED.depends_on_facts_json,
                        citation_clause_ids_json = EXCLUDED.citation_clause_ids_json,
                        last_rule_execution_id = EXCLUDED.last_rule_execution_id,
                        rationale = EXCLUDED.rationale,
                        case_revision = EXCLUDED.case_revision,
                        source_reference = EXCLUDED.source_reference,
                        clause_reference = EXCLUDED.clause_reference,
                        evidence_references_json = EXCLUDED.evidence_references_json,
                        updated_at = timezone('utc', now())
                    """,
                    (
                        case_uuid,
                        item.requirement_code,
                        item.title,
                        item.applicability.value,
                        item.fulfilment_status.value,
                        Jsonb(item.depends_on_facts),
                        Jsonb(item.citation_clause_refs),
                        exec_fk,
                        item.rationale,
                        item.case_revision,
                        item.source_reference,
                        item.clause_reference,
                        Jsonb(item.model_dump(mode="json")),
                    ),
                )

        # 6. Readiness Packs & structured SourceVault citation links
        cur.execute(
            """
            SELECT EXISTS (
                SELECT 1 FROM information_schema.columns
                WHERE table_schema = 'public'
                  AND table_name = 'readiness_packs'
                  AND column_name = 'artifact_sha256'
            ) AS has_phase5_artifacts
            """
        )
        has_phase5_artifacts = bool((cur.fetchone() or {}).get("has_phase5_artifacts"))

        for pack in aggregate.packs:
            pack_uuid = _to_uuid(pack.pack_id)
            art = pack.artifact
            if has_phase5_artifacts:
                cur.execute(
                    """
                    INSERT INTO public.readiness_packs (
                        id, case_id, pack_type, version_no, status, watermark_text,
                        payload_json, invalidated_reason, case_revision, readiness_outcome,
                        created_at, invalidated_at,
                        artifact_storage_bucket, artifact_storage_path, artifact_filename,
                        artifact_mime_type, artifact_sha256, artifact_size_bytes,
                        artifact_generated_at, artifact_case_revision, artifact_language
                    )
                    VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        %s, %s, %s, %s, %s, %s, %s, %s, %s
                    )
                    ON CONFLICT (id) DO UPDATE SET
                        status = EXCLUDED.status,
                        invalidated_reason = EXCLUDED.invalidated_reason,
                        invalidated_at = EXCLUDED.invalidated_at,
                        payload_json = EXCLUDED.payload_json,
                        readiness_outcome = EXCLUDED.readiness_outcome,
                        artifact_storage_bucket = COALESCE(
                            public.readiness_packs.artifact_storage_bucket,
                            EXCLUDED.artifact_storage_bucket
                        ),
                        artifact_storage_path = COALESCE(
                            public.readiness_packs.artifact_storage_path,
                            EXCLUDED.artifact_storage_path
                        ),
                        artifact_filename = COALESCE(
                            public.readiness_packs.artifact_filename,
                            EXCLUDED.artifact_filename
                        ),
                        artifact_mime_type = COALESCE(
                            public.readiness_packs.artifact_mime_type,
                            EXCLUDED.artifact_mime_type
                        ),
                        artifact_sha256 = COALESCE(
                            public.readiness_packs.artifact_sha256,
                            EXCLUDED.artifact_sha256
                        ),
                        artifact_size_bytes = COALESCE(
                            public.readiness_packs.artifact_size_bytes,
                            EXCLUDED.artifact_size_bytes
                        ),
                        artifact_generated_at = COALESCE(
                            public.readiness_packs.artifact_generated_at,
                            EXCLUDED.artifact_generated_at
                        ),
                        artifact_case_revision = COALESCE(
                            public.readiness_packs.artifact_case_revision,
                            EXCLUDED.artifact_case_revision
                        ),
                        artifact_language = COALESCE(
                            public.readiness_packs.artifact_language,
                            EXCLUDED.artifact_language
                        )
                    """,
                    (
                        pack_uuid,
                        case_uuid,
                        pack.pack_type.value,
                        pack.version_no,
                        pack.status,
                        pack.synthetic_watermark,
                        Jsonb(pack.model_dump(mode="json")),
                        pack.invalidated_reason,
                        pack.case_revision,
                        pack.readiness_outcome.value,
                        pack.created_at,
                        pack.invalidated_at,
                        art.storage_bucket if art else None,
                        art.storage_object_path if art else None,
                        art.filename if art else None,
                        art.mime_type if art else None,
                        art.sha256_hash if art else None,
                        art.size_bytes if art else None,
                        art.generated_at if art else None,
                        art.case_revision if art else None,
                        art.language_code if art else None,
                    ),
                )
            else:
                cur.execute(
                    """
                    INSERT INTO public.readiness_packs (
                        id, case_id, pack_type, version_no, status, watermark_text,
                        payload_json, invalidated_reason, case_revision, readiness_outcome,
                        created_at, invalidated_at
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO UPDATE SET
                        status = EXCLUDED.status,
                        invalidated_reason = EXCLUDED.invalidated_reason,
                        invalidated_at = EXCLUDED.invalidated_at,
                        payload_json = EXCLUDED.payload_json,
                        readiness_outcome = EXCLUDED.readiness_outcome
                    """,
                    (
                        pack_uuid,
                        case_uuid,
                        pack.pack_type.value,
                        pack.version_no,
                        pack.status,
                        pack.synthetic_watermark,
                        Jsonb(pack.model_dump(mode="json")),
                        pack.invalidated_reason,
                        pack.case_revision,
                        pack.readiness_outcome.value,
                        pack.created_at,
                        pack.invalidated_at,
                    ),
                )
            if has_stage_c_schema:
                for cite in pack.cited_sources:
                    cur.execute(
                        """
                        INSERT INTO public.readiness_pack_source_citations (
                            case_id, pack_id, source_id, clause_id,
                            source_code, source_version, clause_ref
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (pack_id, source_id, clause_ref) DO NOTHING
                        """,
                        (
                            case_uuid,
                            pack_uuid,
                            _to_uuid(cite.source_id),
                            _optional_uuid(cite.clause_id),
                            cite.source_code,
                            cite.source_version,
                            cite.clause_ref,
                        ),
                    )
                clause_refs = sorted(
                    {
                        item.clause_reference
                        for item in pack.requirement_ledger
                        if item.clause_reference
                    }
                )
                if clause_refs and not pack.cited_sources:
                    cur.execute(
                        """
                        SELECT rs.id AS source_id, sc.id AS clause_id,
                               rs.source_code, rs.version_label, sc.clause_ref
                        FROM public.regulatory_sources rs
                        JOIN public.source_clauses sc ON sc.source_id = rs.id
                        WHERE rs.review_status = 'active'
                          AND rs.journey_code = %s
                          AND rs.is_synthetic = %s
                          AND sc.clause_ref = ANY(%s)
                        """,
                        (aggregate.journey_id, aggregate.is_synthetic, clause_refs),
                    )
                    for ref_row in cur.fetchall():
                        cur.execute(
                            """
                            INSERT INTO public.readiness_pack_source_citations (
                                case_id, pack_id, source_id, clause_id,
                                source_code, source_version, clause_ref
                            )
                            VALUES (%s, %s, %s, %s, %s, %s, %s)
                            ON CONFLICT (pack_id, source_id, clause_ref) DO NOTHING
                            """,
                            (
                                case_uuid,
                                pack_uuid,
                                str(ref_row["source_id"]),
                                str(ref_row["clause_id"]),
                                str(ref_row["source_code"]),
                                str(ref_row["version_label"]),
                                str(ref_row["clause_ref"]),
                            ),
                        )

        # 7. PathDelta history (append-only)
        cur.execute("SELECT id FROM public.path_deltas WHERE case_id = %s", (case_uuid,))
        existing_delta_ids = {str(r["id"]) for r in cur.fetchall()}
        for delta in aggregate.delta_history:
            d_uuid = _to_uuid(delta.delta_id)
            if d_uuid in existing_delta_ids:
                continue
            trig_ver = (
                _optional_uuid(delta.trigger_version_id)
                if delta.trigger_version_id
                and _to_uuid(delta.trigger_version_id) in existing_version_ids
                else None
            )
            prev_ex = (
                _optional_uuid(delta.previous_execution_id)
                if delta.previous_execution_id
                and _to_uuid(delta.previous_execution_id) in existing_exec_ids
                else None
            )
            curr_ex = _to_uuid(delta.current_execution_id)
            if curr_ex not in existing_exec_ids:
                continue
            cur.execute(
                """
                INSERT INTO public.path_deltas (
                    id, case_id, previous_execution_id, current_execution_id,
                    trigger_fact_key, trigger_version_id, delta_summary_json,
                    invalidated_pack_ids_json, created_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO NOTHING
                """,
                (
                    d_uuid,
                    case_uuid,
                    prev_ex,
                    curr_ex,
                    delta.trigger_fact_key,
                    trig_ver,
                    Jsonb(delta.model_dump(mode="json")),
                    Jsonb(delta.invalidated_pack_ids),
                    delta.created_at,
                ),
            )
            existing_delta_ids.add(d_uuid)

        # 8. EvidenceGraph relational edges
        if aggregate.latest_evidence_graph:
            cur.execute("SELECT id FROM public.evidence_edges WHERE case_id = %s", (case_uuid,))
            existing_edge_ids = {str(r["id"]) for r in cur.fetchall()}
            for edge in aggregate.latest_evidence_graph.edges:
                e_uuid = _to_uuid(edge.edge_id)
                if e_uuid in existing_edge_ids:
                    continue
                cur.execute(
                    """
                    INSERT INTO public.evidence_edges (
                        id, case_id, from_node_type, from_node_id, relationship_type,
                        to_node_type, to_node_id, metadata_json, external_from_id,
                        external_to_id, case_revision
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (id) DO NOTHING
                    """,
                    (
                        e_uuid,
                        case_uuid,
                        edge.from_type.value,
                        _to_uuid(edge.from_id),
                        edge.relationship,
                        edge.to_type.value,
                        _to_uuid(edge.to_id),
                        Jsonb({"from": edge.from_id, "to": edge.to_id}),
                        edge.from_id,
                        edge.to_id,
                        aggregate.latest_evidence_graph.case_revision,
                    ),
                )
                existing_edge_ids.add(e_uuid)

    def _sync_escalations_and_decisions(
        self,
        cur: Any,
        aggregate: BusinessCaseAggregate,
        principal: AuthPrincipal,
        *,
        has_phase6_schema: bool,
    ) -> None:
        if not aggregate.escalations:
            return
        case_uuid = _to_uuid(aggregate.case_id)
        cur.execute(
            "SELECT * FROM public.escalation_cases WHERE case_id = %s",
            (case_uuid,),
        )
        existing_esc = {str(r["id"]): dict(r) for r in cur.fetchall()}

        for esc in aggregate.escalations:
            esc_uuid = _to_uuid(esc.escalation_id)
            old_row = existing_esc.get(esc_uuid)
            dossier_payload = esc.dossier.model_dump(mode="json") if esc.dossier else {}
            if old_row is None:
                if has_phase6_schema:
                    cur.execute(
                        """
                        INSERT INTO public.escalation_cases (
                            id, case_id, trigger_reason, summary, unresolved_items_json,
                            status, assigned_reviewer_id, reviewer_notes, decision_json,
                            requested_questions_json, clarification_response, dossier_json,
                            case_revision, ruleset_version, resolved_by, resolved_at,
                            last_action_by, last_action_at, created_at, updated_at
                        )
                        VALUES (
                            %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                            %s, %s, %s, %s, %s, %s, %s, %s
                        )
                        ON CONFLICT (id) DO NOTHING
                        """,
                        (
                            esc_uuid,
                            case_uuid,
                            esc.trigger_reason.value,
                            esc.summary,
                            Jsonb(esc.unresolved_items),
                            esc.status,
                            _optional_uuid(esc.assigned_reviewer_id),
                            esc.reviewer_notes,
                            Jsonb(esc.decision_json) if esc.decision_json is not None else None,
                            Jsonb(esc.requested_questions),
                            esc.clarification_response,
                            Jsonb(dossier_payload),
                            esc.case_revision,
                            esc.ruleset_version,
                            _optional_uuid(esc.resolved_by),
                            esc.resolved_at,
                            _optional_uuid(esc.last_action_by),
                            esc.last_action_at,
                            esc.created_at,
                            esc.updated_at,
                        ),
                    )
                else:
                    cur.execute(
                        """
                        INSERT INTO public.escalation_cases (
                            id, case_id, trigger_reason, summary, unresolved_items_json,
                            status, assigned_reviewer_id, created_at, updated_at
                        )
                        VALUES (
                            %s, %s, %s, %s, %s, %s, %s,
                            timezone('utc', now()), timezone('utc', now())
                        )
                        ON CONFLICT (id) DO NOTHING
                        """,
                        (
                            esc_uuid,
                            case_uuid,
                            esc.trigger_reason.value,
                            esc.summary,
                            Jsonb(esc.unresolved_items),
                            esc.status,
                            _optional_uuid(esc.assigned_reviewer_id),
                        ),
                    )
                existing_esc[esc_uuid] = {"id": esc_uuid, "status": esc.status}
            else:
                old_rev_id = (
                    str(old_row["assigned_reviewer_id"])
                    if old_row.get("assigned_reviewer_id")
                    else None
                )
                old_res_by = str(old_row["resolved_by"]) if old_row.get("resolved_by") else None
                changed = (
                    str(old_row["status"]) != esc.status
                    or old_rev_id != _optional_uuid(esc.assigned_reviewer_id)
                    or (old_row.get("reviewer_notes") or None) != (esc.reviewer_notes or None)
                    or (old_row.get("decision_json") or None) != (esc.decision_json or None)
                    or list(old_row.get("requested_questions_json") or [])
                    != list(esc.requested_questions)
                    or (old_row.get("clarification_response") or None)
                    != (esc.clarification_response or None)
                    or str(old_row.get("summary") or "") != esc.summary
                    or old_res_by != _optional_uuid(esc.resolved_by)
                )
                if not changed:
                    pass
                elif has_phase6_schema:
                    if principal.role == UserRole.MSME_APPLICANT and (
                        str(old_row["status"]) == "returned_to_user"
                    ):
                        # Owner only updates response + target open/in_review state
                        cur.execute(
                            """
                            UPDATE public.escalation_cases
                            SET status = %s,
                                clarification_response = %s,
                                dossier_json = %s,
                                case_revision = %s,
                                ruleset_version = %s,
                                last_action_by = %s,
                                last_action_at = %s,
                                updated_at = timezone('utc', now())
                            WHERE id = %s AND case_id = %s
                            """,
                            (
                                esc.status,
                                esc.clarification_response,
                                Jsonb(dossier_payload),
                                esc.case_revision,
                                esc.ruleset_version,
                                _optional_uuid(esc.last_action_by),
                                esc.last_action_at,
                                esc_uuid,
                                case_uuid,
                            ),
                        )
                    elif principal.role in {UserRole.REVIEWER, UserRole.ADMIN}:
                        cur.execute(
                            """
                            UPDATE public.escalation_cases
                            SET summary = %s,
                                unresolved_items_json = %s,
                                status = %s,
                                assigned_reviewer_id = %s,
                                reviewer_notes = %s,
                                decision_json = %s,
                                requested_questions_json = %s,
                                clarification_response = %s,
                                dossier_json = %s,
                                case_revision = %s,
                                ruleset_version = %s,
                                resolved_by = %s,
                                resolved_at = %s,
                                last_action_by = %s,
                                last_action_at = %s,
                                updated_at = timezone('utc', now())
                            WHERE id = %s AND case_id = %s
                            """,
                            (
                                esc.summary,
                                Jsonb(esc.unresolved_items),
                                esc.status,
                                _optional_uuid(esc.assigned_reviewer_id),
                                esc.reviewer_notes,
                                Jsonb(esc.decision_json) if esc.decision_json is not None else None,
                                Jsonb(esc.requested_questions),
                                esc.clarification_response,
                                Jsonb(dossier_payload),
                                esc.case_revision,
                                esc.ruleset_version,
                                _optional_uuid(esc.resolved_by),
                                esc.resolved_at,
                                _optional_uuid(esc.last_action_by),
                                esc.last_action_at,
                                esc_uuid,
                                case_uuid,
                            ),
                        )
                elif principal.role in {UserRole.REVIEWER, UserRole.ADMIN}:
                    cur.execute(
                        """
                        UPDATE public.escalation_cases
                        SET summary = %s,
                            unresolved_items_json = %s,
                            status = %s,
                            assigned_reviewer_id = %s,
                            updated_at = timezone('utc', now())
                        WHERE id = %s AND case_id = %s
                        """,
                        (
                            esc.summary,
                            Jsonb(esc.unresolved_items),
                            esc.status,
                            _optional_uuid(esc.assigned_reviewer_id),
                            esc_uuid,
                            case_uuid,
                        ),
                    )

            if has_phase6_schema and esc.decision_history:
                cur.execute(
                    "SELECT id FROM public.escalation_decisions WHERE escalation_id = %s",
                    (esc_uuid,),
                )
                existing_dec_ids = {str(r["id"]) for r in cur.fetchall()}
                for dec in esc.decision_history:
                    d_uuid = _to_uuid(dec.decision_id)
                    if d_uuid in existing_dec_ids:
                        continue
                    cur.execute(
                        """
                        INSERT INTO public.escalation_decisions (
                            id, escalation_id, case_id, action_type, from_status, to_status,
                            actor_user_id, actor_role, assigned_reviewer_id, summary,
                            details_json, case_revision, ruleset_version, created_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (id) DO NOTHING
                        """,
                        (
                            d_uuid,
                            esc_uuid,
                            case_uuid,
                            dec.action_type.value,
                            dec.from_status,
                            dec.to_status,
                            _to_uuid(dec.actor_user_id),
                            dec.actor_role,
                            _optional_uuid(dec.assigned_reviewer_id),
                            dec.summary,
                            Jsonb(dec.details),
                            dec.case_revision,
                            dec.ruleset_version,
                            dec.created_at,
                        ),
                    )
                    existing_dec_ids.add(d_uuid)

    def _hydrate_case(self, cur: Any, case_row: dict[str, Any]) -> BusinessCaseAggregate:
        case_uuid = str(case_row["id"])

        # Facts + ordered versions + contradictions
        cur.execute(
            "SELECT * FROM public.business_facts WHERE case_id = %s ORDER BY created_at",
            (case_uuid,),
        )
        fact_rows = list(cur.fetchall())
        cur.execute(
            "SELECT * FROM public.business_fact_versions WHERE case_id = %s "
            "ORDER BY created_at, version_no",
            (case_uuid,),
        )
        ver_rows = list(cur.fetchall())
        cur.execute(
            "SELECT * FROM public.fact_contradictions WHERE case_id = %s ORDER BY created_at",
            (case_uuid,),
        )
        con_rows = list(cur.fetchall())

        versions_by_fact: dict[str, list[BusinessFactVersion]] = {}
        for vr in ver_rows:
            raw_norm = vr["fact_value_json"]
            norm_val = (
                raw_norm.get("value")
                if isinstance(raw_norm, dict) and "value" in raw_norm
                else raw_norm
            )
            raw_orig = vr.get("raw_value_json")
            orig_val = (
                raw_orig.get("value")
                if isinstance(raw_orig, dict) and "value" in raw_orig
                else raw_orig
            )
            fid = str(vr["fact_id"])
            versions_by_fact.setdefault(fid, []).append(
                BusinessFactVersion(
                    version_id=str(vr["id"]),
                    fact_id=fid,
                    case_id=case_uuid,
                    fact_key=next(
                        (str(fr["fact_key"]) for fr in fact_rows if str(fr["id"]) == fid),
                        "",
                    ),
                    data_type=FactDataType(str(vr["value_type"])),
                    version_no=int(vr["version_no"]),
                    normalized_value=norm_val,
                    raw_value=orig_val,
                    minor_units_paise=vr.get("minor_units_paise"),
                    units=vr.get("units"),
                    currency=vr.get("currency"),
                    is_explicit_null=bool(vr.get("is_explicit_null", False)),
                    source_evidence_ref=str(vr.get("source_evidence_ref") or "turn:legacy"),
                    source_document_id=(
                        str(vr["source_document_id"]) if vr.get("source_document_id") else None
                    ),
                    source_type=str(vr["source_type"]),
                    confirmation_status=ConfirmationStatus(str(vr["confirmation_status"])),
                    verification_status=FactVerificationStatus(str(vr["verification_status"])),
                    is_decision_critical=bool(vr.get("is_decision_critical", False)),
                    superseded_version_id=(
                        str(vr["superseded_by_version_id"])
                        if vr.get("superseded_by_version_id")
                        else None
                    ),
                    correction_reason=vr.get("change_reason"),
                    idempotency_key=vr.get("idempotency_key"),
                    timestamp=vr["created_at"],
                )
            )

        cons_by_key: dict[str, list[FactContradiction]] = {}
        for cr in con_rows:
            fk = str(cr["fact_key"])
            cons_by_key.setdefault(fk, []).append(
                FactContradiction(
                    contradiction_id=str(cr["id"]),
                    case_id=case_uuid,
                    fact_key=fk,
                    version_a_id=str(cr["version_a_id"]),
                    version_b_id=str(cr["version_b_id"]),
                    conflict_description=str(cr["conflict_description"]),
                    resolution_status=str(cr["resolution_status"]),
                    resolved_by_version_id=(
                        str(cr["resolved_by"]) if cr.get("resolved_by") else None
                    ),
                    created_at=cr["created_at"],
                    resolved_at=cr.get("resolved_at"),
                )
            )

        facts_map: dict[str, BusinessFactRecord] = {}
        for fr in fact_rows:
            fid = str(fr["id"])
            fk = str(fr["fact_key"])
            facts_map[fk] = BusinessFactRecord(
                fact_id=fid,
                case_id=case_uuid,
                fact_key=fk,
                data_type=FactDataType(str(fr.get("data_type") or "string")),
                current_version_id=(
                    str(fr["current_version_id"]) if fr.get("current_version_id") else None
                ),
                is_decision_critical=bool(fr.get("is_decision_critical", False)),
                verification_status=FactVerificationStatus(str(fr["verification_status"])),
                versions=versions_by_fact.get(fid, []),
                open_contradictions=cons_by_key.get(fk, []),
            )

        # Evidence items
        cur.execute(
            "SELECT * FROM public.case_evidence_submissions WHERE case_id = %s ORDER BY created_at",
            (case_uuid,),
        )
        evidence_items = [
            EvidenceSubmissionRecord(
                evidence_id=str(er["evidence_key"]),
                case_id=case_uuid,
                evidence_type=str(er["evidence_type"]),
                title=str(er["title"]),
                status=str(er["status"]),
                storage_document_id=(
                    str(er["storage_document_id"]) if er.get("storage_document_id") else None
                ),
                created_at=er["created_at"],
            )
            for er in cur.fetchall()
        ]

        # Private Storage documents
        cur.execute(
            "SELECT * FROM public.documents WHERE case_id = %s ORDER BY created_at",
            (case_uuid,),
        )
        documents = [
            CaseDocumentRecord(
                document_id=str(dr["id"]),
                case_id=case_uuid,
                uploaded_by=str(dr["uploaded_by"]),
                document_type=str(dr["document_type"]),
                original_filename=str(dr["original_filename"]),
                mime_type=str(dr["mime_type"]),
                file_size_bytes=int(dr["file_size_bytes"]),
                storage_bucket=str(dr["storage_bucket"]),
                storage_object_path=str(dr["storage_object_path"]),
                sha256_hash=str(dr["sha256_hash"]),
                intake_status=str(dr["intake_status"]),
                rejection_reason=dr.get("rejection_reason"),
                page_count=dr.get("page_count"),
                image_width=dr.get("image_width"),
                image_height=dr.get("image_height"),
                is_scanned=bool(dr["is_scanned"]) if dr.get("is_scanned") is not None else None,
                created_at=dr["created_at"],
            )
            for dr in cur.fetchall()
        ]
        doc_by_id = {d.document_id: d for d in documents}

        # Evaluation history & PathDeltas
        cur.execute(
            "SELECT * FROM public.rule_executions WHERE case_id = %s ORDER BY executed_at",
            (case_uuid,),
        )
        eval_history = [
            EvaluationSnapshot.model_validate(er["outcome_summary_json"]) for er in cur.fetchall()
        ]
        latest_eval = eval_history[-1] if eval_history else None

        # Stage C DocIntel extractions (hydrated safely only when 0006 schema applied)
        cur.execute(
            """
            SELECT EXISTS (
                SELECT 1 FROM information_schema.tables
                WHERE table_schema = 'public' AND table_name = 'readiness_pack_source_citations'
            ) AS has_stage_c
            """
        )
        has_stage_c_schema = bool((cur.fetchone() or {}).get("has_stage_c"))
        document_extractions: list[DocumentExtractionRecord] = []
        if has_stage_c_schema:
            cur.execute(
                "SELECT * FROM public.document_extractions WHERE case_id = %s ORDER BY created_at",
                (case_uuid,),
            )
            for er in cur.fetchall():
                warns = list(er.get("quality_warnings_json") or [])
                parent_doc = doc_by_id.get(str(er["document_id"]))
                if parent_doc is not None:
                    parent_doc.ocr_backend = er.get("ocr_backend_used")
                    parent_doc.quality_warnings = list(warns)
                document_extractions.append(
                    DocumentExtractionRecord.model_validate(
                        {
                            "extraction_id": str(er["id"]),
                            "document_id": str(er["document_id"]),
                            "case_id": case_uuid,
                            "document_type": (
                                parent_doc.document_type if parent_doc else "synthetic_fixture"
                            ),
                            "extractor_provider": str(er["extractor_provider"]),
                            "extracted_text": str(er.get("extracted_text") or ""),
                            "quality": {
                                "page_count": (parent_doc.page_count if parent_doc else None) or 1,
                                "image_width": parent_doc.image_width if parent_doc else None,
                                "image_height": parent_doc.image_height if parent_doc else None,
                                "is_scanned": bool(
                                    parent_doc.is_scanned
                                    if parent_doc and parent_doc.is_scanned is not None
                                    else False
                                ),
                                "quality_warnings": warns,
                                "ocr_backend_used": er.get("ocr_backend_used"),
                            },
                            "extracted_fields": list(er.get("extracted_fields_json") or []),
                            "validation_errors": list(er.get("validation_errors_json") or []),
                            "discrepancies": list(er.get("discrepancies_json") or []),
                            "source_facts": list(er.get("source_facts_json") or []),
                            "page_numbers": list(er.get("page_numbers_json") or []),
                            "bounding_boxes": list(er.get("bounding_boxes_json") or []),
                            "confidence_notes": er.get("confidence_notes"),
                            "prompt_injection_flagged": bool(
                                er.get("prompt_injection_flagged") or False
                            ),
                            "reviewed_status": str(er.get("reviewed_status") or "pending"),
                            "reviewed_by": str(er["reviewed_by"])
                            if er.get("reviewed_by")
                            else None,
                            "created_at": er["created_at"],
                        }
                    )
                )

        cur.execute(
            "SELECT * FROM public.path_deltas WHERE case_id = %s ORDER BY created_at",
            (case_uuid,),
        )
        delta_history = [
            PathDeltaSummary.model_validate(dr["delta_summary_json"]) for dr in cur.fetchall()
        ]

        # Readiness packs + structured source citations + fail-closed source-review invalidation
        cur.execute(
            "SELECT * FROM public.readiness_packs WHERE case_id = %s ORDER BY version_no",
            (case_uuid,),
        )
        raw_pack_rows = list(cur.fetchall())
        citations_by_pack: dict[str, list[StructuredSourceCitation]] = {}
        superseded_pack_ids: set[str] = set()
        ruleset_review_required = False
        if has_stage_c_schema:
            cur.execute(
                """
                SELECT rpsc.pack_id, rpsc.source_id, rpsc.clause_id, rpsc.source_code,
                       rpsc.source_version, rpsc.clause_ref, rs.review_status
                FROM public.readiness_pack_source_citations rpsc
                JOIN public.regulatory_sources rs ON rs.id = rpsc.source_id
                WHERE rpsc.case_id = %s
                """,
                (case_uuid,),
            )
            for cr in cur.fetchall():
                pid = str(cr["pack_id"])
                citations_by_pack.setdefault(pid, []).append(
                    StructuredSourceCitation(
                        source_id=str(cr["source_id"]),
                        clause_id=str(cr["clause_id"]) if cr.get("clause_id") else None,
                        source_code=str(cr["source_code"]),
                        source_version=str(cr["source_version"]),
                        clause_ref=str(cr["clause_ref"]),
                    )
                )
                if str(cr["review_status"]) in {"superseded", "rejected"}:
                    superseded_pack_ids.add(pid)
            active_rs_id = case_row.get("active_ruleset_id") or SYNTHETIC_RULESET_UUID
            cur.execute(
                "SELECT source_change_review_required FROM public.rulesets WHERE id = %s",
                (active_rs_id,),
            )
            rs_flag_row = cur.fetchone()
            ruleset_review_required = bool(
                rs_flag_row and rs_flag_row.get("source_change_review_required")
            )

        packs: list[StructuredDecisionPack] = []
        for pr in raw_pack_rows:
            pid = str(pr["id"])
            pack_obj = StructuredDecisionPack.model_validate(pr["payload_json"])
            pack_status = str(pr["status"])
            inv_reason = pr.get("invalidated_reason")
            inv_at = pr.get("invalidated_at")
            if pack_status in {"current", "draft"} and (
                ruleset_review_required or pid in superseded_pack_ids
            ):
                # Fail closed after crash/restart whenever underlying sources/rules changed
                pack_status = "invalidated"
                inv_reason = inv_reason or (
                    "Source change or superseded clause detected; ruleset review required."
                )
                inv_at = inv_at or datetime.now(UTC)
            pack_cites = citations_by_pack.get(pid) or pack_obj.cited_sources
            hydrated_artifact = pack_obj.artifact
            if pr.get("artifact_sha256") and pr.get("artifact_storage_path"):
                hydrated_artifact = ReadinessPdfArtifactMeta(
                    storage_bucket=str(pr.get("artifact_storage_bucket") or "readiness-artifacts"),
                    storage_object_path=str(pr["artifact_storage_path"]),
                    filename=str(pr.get("artifact_filename") or "readiness-pack.pdf"),
                    mime_type=str(pr.get("artifact_mime_type") or "application/pdf"),
                    sha256_hash=str(pr["artifact_sha256"]),
                    size_bytes=int(pr.get("artifact_size_bytes") or 1),
                    generated_at=pr.get("artifact_generated_at") or pr["created_at"],
                    case_revision=int(
                        pr.get("artifact_case_revision")
                        if pr.get("artifact_case_revision") is not None
                        else pack_obj.case_revision
                    ),
                    language_code=str(pr.get("artifact_language") or "en-IN"),
                )
            final_status = "invalidated" if pack_status == "invalidated" else pack_obj.status
            packs.append(
                pack_obj.model_copy(
                    update={
                        "status": final_status,
                        "is_complete_mock_package": (
                            pack_obj.is_complete_mock_package and final_status == "current"
                        ),
                        "invalidated_reason": inv_reason or pack_obj.invalidated_reason,
                        "invalidated_at": inv_at or pack_obj.invalidated_at,
                        "cited_sources": pack_cites,
                        "artifact": hydrated_artifact,
                    }
                )
            )

        # Escalations & append-only decisions (Phase 6 schema compatible)
        has_phase6_schema = self._has_phase6_schema(cur)
        decisions_by_esc: dict[str, list[EscalationDecisionRecord]] = {}
        if has_phase6_schema:
            cur.execute(
                "SELECT * FROM public.escalation_decisions WHERE case_id = %s ORDER BY created_at",
                (case_uuid,),
            )
            for dr in cur.fetchall():
                esc_key = str(dr["escalation_id"])
                decisions_by_esc.setdefault(esc_key, []).append(
                    EscalationDecisionRecord(
                        decision_id=str(dr["id"]),
                        escalation_id=esc_key,
                        case_id=case_uuid,
                        action_type=EscalationActionType(str(dr["action_type"])),
                        from_status=dr.get("from_status"),
                        to_status=dr.get("to_status"),
                        actor_user_id=str(dr["actor_user_id"]),
                        actor_role=str(dr["actor_role"]),
                        assigned_reviewer_id=(
                            str(dr["assigned_reviewer_id"])
                            if dr.get("assigned_reviewer_id")
                            else None
                        ),
                        summary=str(dr["summary"]),
                        details=dict(dr.get("details_json") or {}),
                        case_revision=int(dr.get("case_revision") or 0),
                        ruleset_version=str(dr.get("ruleset_version") or "1.0.0-synthetic"),
                        created_at=dr["created_at"],
                    )
                )

        cur.execute(
            "SELECT * FROM public.escalation_cases WHERE case_id = %s ORDER BY created_at",
            (case_uuid,),
        )
        escalations: list[EscalationSummary] = []
        for ecr in cur.fetchall():
            esc_id = str(ecr["id"])
            dossier_raw = ecr.get("dossier_json")
            dossier_obj = (
                EscalationDossierPacket.model_validate(dossier_raw)
                if isinstance(dossier_raw, dict) and dossier_raw
                else None
            )
            escalations.append(
                EscalationSummary(
                    escalation_id=esc_id,
                    case_id=case_uuid,
                    trigger_reason=EscalationTriggerReason(str(ecr["trigger_reason"])),
                    summary=str(ecr["summary"]),
                    unresolved_items=list(ecr.get("unresolved_items_json") or []),
                    status=str(ecr["status"]),
                    assigned_reviewer_id=(
                        str(ecr["assigned_reviewer_id"])
                        if ecr.get("assigned_reviewer_id")
                        else None
                    ),
                    reviewer_notes=ecr.get("reviewer_notes"),
                    decision_json=ecr.get("decision_json"),
                    requested_questions=list(ecr.get("requested_questions_json") or []),
                    clarification_response=ecr.get("clarification_response"),
                    dossier=dossier_obj,
                    decision_history=decisions_by_esc.get(esc_id, []),
                    case_revision=int(
                        ecr.get("case_revision")
                        if ecr.get("case_revision") is not None
                        else case_row["case_revision"]
                    ),
                    ruleset_version=str(ecr.get("ruleset_version") or "1.0.0-synthetic"),
                    resolved_by=str(ecr["resolved_by"]) if ecr.get("resolved_by") else None,
                    resolved_at=ecr.get("resolved_at"),
                    last_action_by=(
                        str(ecr["last_action_by"]) if ecr.get("last_action_by") else None
                    ),
                    last_action_at=ecr.get("last_action_at"),
                    created_at=ecr["created_at"],
                    updated_at=ecr["updated_at"],
                )
            )

        # Conversation turns
        cur.execute(
            "SELECT * FROM public.conversation_turns WHERE case_id = %s ORDER BY sequence_no",
            (case_uuid,),
        )
        turns = [
            SpeechEvidenceRecord(
                turn_id=str(tr.get("external_turn_id") or tr["id"]),
                case_id=case_uuid,
                case_revision=int(case_row["case_revision"]),
                channel=str(tr["channel"]),
                provider_name=str(
                    tr.get("provider_name") or tr.get("stt_provider") or "text_fallback"
                ),
                provider_model=str(tr.get("provider_model") or "unknown"),
                requested_language=str(tr["input_language"]),
                detected_language=tr.get("detected_language"),
                language_detection_probability=tr.get("language_detection_probability"),
                raw_transcription=str(tr["raw_transcript"]),
                normalized_transcription=tr.get("normalized_transcription"),
                audio_duration_seconds=tr.get("audio_duration_seconds"),
                processing_latency_ms=int(tr.get("stt_latency_ms") or 0),
                provider_request_id=tr.get("provider_request_id"),
                confidence_metadata=tr.get("confidence_metadata_json"),
                processing_status=str(tr.get("processing_status") or "completed"),
                timestamp=tr["created_at"],
            )
            for tr in cur.fetchall()
        ]

        # Candidate facts
        cur.execute(
            "SELECT * FROM public.case_candidate_facts WHERE case_id = %s ORDER BY created_at",
            (case_uuid,),
        )
        candidates: list[CandidateFactRecord] = []
        for cfr in cur.fetchall():
            nv_raw = cfr.get("normalized_value_json")
            nv = nv_raw.get("value") if isinstance(nv_raw, dict) and "value" in nv_raw else nv_raw
            candidates.append(
                CandidateFactRecord(
                    candidate_id=str(cfr["id"]),
                    field_id=str(cfr["field_id"]),
                    raw_extracted_value=str(cfr["raw_extracted_value"]),
                    normalized_value=nv,
                    minor_units_paise=cfr.get("minor_units_paise"),
                    value_type=FactDataType(str(cfr["value_type"])),
                    currency=cfr.get("currency"),
                    units=cfr.get("units"),
                    transcript_evidence_span=str(cfr["transcript_evidence_span"]),
                    extraction_status=CandidateExtractionStatus(str(cfr["extraction_status"])),
                    ambiguity_flags=list(cfr.get("ambiguity_flags_json") or []),
                    correction_target=cfr.get("correction_target"),
                    requires_confirmation=bool(cfr.get("requires_confirmation", True)),
                    clarification_reason=cfr.get("clarification_reason"),
                    source_turn_id=str(cfr["source_turn_id"] or "turn-legacy"),
                    source_case_revision=int(cfr["source_case_revision"]),
                    confirmation_state=str(cfr["confirmation_state"]),
                    created_at=cfr["created_at"],
                )
            )

        # Processing metrics
        cur.execute(
            "SELECT * FROM public.voice_processing_metrics WHERE case_id = %s ORDER BY created_at",
            (case_uuid,),
        )
        metrics = [
            VoiceProcessingMetric(
                metric_id=str(mr["id"]),
                turn_id=str(mr["turn_id"]),
                channel=str(mr["channel"]),
                stt_status=str(mr["stt_status"]),
                llm_status=str(mr["llm_status"]),
                tts_status=str(mr["tts_status"]),
                stt_latency_ms=mr.get("stt_latency_ms"),
                llm_latency_ms=mr.get("llm_latency_ms"),
                rule_latency_ms=mr.get("rule_latency_ms"),
                tts_latency_ms=mr.get("tts_latency_ms"),
                end_to_end_latency_ms=mr.get("end_to_end_latency_ms"),
                prompt_tokens=int(mr["prompt_tokens"]),
                completion_tokens=int(mr["completion_tokens"]),
                total_tokens=int(mr["total_tokens"]),
                stt_model=mr.get("stt_model"),
                llm_model=mr.get("llm_model"),
                tts_model=mr.get("tts_model"),
                created_at=mr["created_at"],
            )
            for mr in cur.fetchall()
        ]

        # Audit logs
        cur.execute(
            "SELECT * FROM public.audit_logs WHERE case_id = %s ORDER BY created_at",
            (case_uuid,),
        )
        audit_logs = [
            AuditEventRecord(
                audit_id=str(ar["id"]),
                case_id=case_uuid,
                actor_user_id=str(ar["actor_user_id"] or case_row["owner_user_id"]),
                actor_role=str(ar["actor_role"]),
                event_type=str(ar["event_type"]),
                action=str(ar["action"]),
                case_revision=int(ar.get("case_revision") or 0),
                detail=dict(ar.get("after_state_json") or {}),
                created_at=ar["created_at"],
            )
            for ar in cur.fetchall()
        ]

        q_plan = (
            QuestionPlanResult.model_validate(case_row["latest_question_plan_json"])
            if case_row.get("latest_question_plan_json")
            else None
        )
        ev_graph = (
            EvidenceGraphSnapshot.model_validate(case_row["latest_evidence_graph_json"])
            if case_row.get("latest_evidence_graph_json")
            else None
        )

        return BusinessCaseAggregate(
            case_id=case_uuid,
            case_code=str(case_row["case_code"]),
            owner_user_id=str(case_row["owner_user_id"]),
            business_name=str(case_row["business_name"]),
            journey_id=str(case_row["journey_code"]),
            journey_version=str(case_row.get("journey_version") or "1.0.0-synthetic"),
            is_synthetic=bool(case_row["is_synthetic"]),
            preferred_language=str(case_row["preferred_language"]),
            case_revision=int(case_row["case_revision"]),
            status=str(case_row["status"]),
            evaluated_pathway=case_row.get("evaluated_pathway_code"),
            facts=facts_map,
            evidence_items=evidence_items,
            documents=documents,
            document_extractions=document_extractions,
            latest_evaluation=latest_eval,
            evaluation_history=eval_history,
            delta_history=delta_history,
            latest_question_plan=q_plan,
            latest_evidence_graph=ev_graph,
            packs=packs,
            escalations=escalations,
            audit_logs=audit_logs,
            conversation_turns=turns,
            pending_candidates=candidates,
            processing_metrics=metrics,
            idempotency_keys_seen=list(case_row.get("idempotency_keys_seen_json") or []),
            idempotency_payloads=dict(case_row.get("idempotency_payloads_json") or {}),
            created_at=case_row["created_at"],
            updated_at=case_row["updated_at"],
        )

    def create_case(
        self,
        aggregate: BusinessCaseAggregate,
        *,
        principal: AuthPrincipal | None = None,
    ) -> BusinessCaseAggregate:
        actor = _require_principal(principal)
        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with least_privilege_rls_transaction(
                conn,
                user_id=actor.user_id,
                role_claim="authenticated",
                app_role=actor.role.value,
            ) as cur:
                self._ensure_self_profile(cur, actor)
                case_uuid = _to_uuid(aggregate.case_id)
                cur.execute(
                    """
                    INSERT INTO public.business_cases (
                        id, owner_user_id, case_code, business_name, is_synthetic, journey_code,
                        journey_version, preferred_language, status, active_ruleset_id,
                        evaluated_pathway_code, case_revision, latest_question_plan_json,
                        latest_evidence_graph_json, idempotency_keys_seen_json,
                        idempotency_payloads_json, created_at, updated_at
                    )
                    VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                    )
                    RETURNING *
                    """,
                    (
                        case_uuid,
                        _to_uuid(aggregate.owner_user_id),
                        aggregate.case_code,
                        aggregate.business_name,
                        aggregate.is_synthetic,
                        aggregate.journey_id,
                        aggregate.journey_version,
                        aggregate.preferred_language,
                        aggregate.status,
                        SYNTHETIC_RULESET_UUID,
                        aggregate.evaluated_pathway,
                        aggregate.case_revision,
                        Jsonb(aggregate.latest_question_plan.model_dump(mode="json"))
                        if aggregate.latest_question_plan
                        else None,
                        Jsonb(aggregate.latest_evidence_graph.model_dump(mode="json"))
                        if aggregate.latest_evidence_graph
                        else None,
                        Jsonb(aggregate.idempotency_keys_seen),
                        Jsonb(aggregate.idempotency_payloads),
                        aggregate.created_at,
                        aggregate.updated_at,
                    ),
                )
                row = dict(cur.fetchone() or {})
                self._sync_children(cur, aggregate, actor)
                return self._hydrate_case(cur, row)

    def get_case(
        self,
        case_id: str,
        *,
        principal: AuthPrincipal | None = None,
    ) -> BusinessCaseAggregate:
        actor = _require_principal(principal)
        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with least_privilege_rls_transaction(
                conn,
                user_id=actor.user_id,
                role_claim="authenticated",
                app_role=actor.role.value,
            ) as cur:
                cur.execute(
                    "SELECT * FROM public.business_cases WHERE id = %s",
                    (_to_uuid(case_id),),
                )
                row = cur.fetchone()
                if row is None:
                    raise NotFoundDomainError(
                        f"Case '{case_id}' was not found or access is restricted by RLS."
                    )
                return self._hydrate_case(cur, dict(row))

    def list_cases_for_owner(
        self,
        owner_user_id: str,
        *,
        principal: AuthPrincipal | None = None,
    ) -> list[BusinessCaseAggregate]:
        actor = _require_principal(principal)
        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with least_privilege_rls_transaction(
                conn,
                user_id=actor.user_id,
                role_claim="authenticated",
                app_role=actor.role.value,
            ) as cur:
                cur.execute(
                    "SELECT * FROM public.business_cases WHERE owner_user_id = %s "
                    "ORDER BY updated_at DESC",
                    (_to_uuid(owner_user_id),),
                )
                rows = [dict(r) for r in cur.fetchall()]
                return [self._hydrate_case(cur, r) for r in rows]

    def list_all_cases(
        self,
        *,
        principal: AuthPrincipal | None = None,
    ) -> list[BusinessCaseAggregate]:
        actor = _require_principal(principal)
        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with least_privilege_rls_transaction(
                conn,
                user_id=actor.user_id,
                role_claim="authenticated",
                app_role=actor.role.value,
            ) as cur:
                # RLS automatically filters rows to caller's permitted scope
                cur.execute("SELECT * FROM public.business_cases ORDER BY updated_at DESC")
                rows = [dict(r) for r in cur.fetchall()]
                return [self._hydrate_case(cur, r) for r in rows]

    def save_case_with_revision_check(
        self,
        aggregate: BusinessCaseAggregate,
        *,
        expected_revision: int,
        principal: AuthPrincipal | None = None,
    ) -> BusinessCaseAggregate:
        actor = _require_principal(principal)
        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with least_privilege_rls_transaction(
                conn,
                user_id=actor.user_id,
                role_claim="authenticated",
                app_role=actor.role.value,
            ) as cur:
                case_uuid = _to_uuid(aggregate.case_id)
                now_utc = datetime.now(UTC)

                # Reviewer-only escalation updates do not own the case row directly; handle
                # reviewer assignment/status cleanly without mutating owner case columns.
                is_owner = _to_uuid(aggregate.owner_user_id) == actor.user_id
                if not is_owner and actor.role.value in {"reviewer", "admin"}:
                    has_phase6_schema = self._has_phase6_schema(cur)
                    cur.execute(
                        """
                        SELECT EXISTS (
                            SELECT 1 FROM information_schema.tables
                            WHERE table_schema = 'public'
                              AND table_name = 'readiness_pack_source_citations'
                        ) AS has_stage_c
                        """
                    )
                    has_stage_c_schema = bool((cur.fetchone() or {}).get("has_stage_c"))

                    if has_phase6_schema:
                        cur.execute(
                            """
                            UPDATE public.business_cases
                            SET status = %s,
                                evaluated_pathway_code = %s,
                                case_revision = %s,
                                latest_question_plan_json = %s,
                                latest_evidence_graph_json = %s,
                                idempotency_keys_seen_json = %s,
                                idempotency_payloads_json = %s,
                                updated_at = %s
                            WHERE id = %s AND case_revision = %s
                            RETURNING *
                            """,
                            (
                                aggregate.status,
                                aggregate.evaluated_pathway,
                                aggregate.case_revision,
                                Jsonb(aggregate.latest_question_plan.model_dump(mode="json"))
                                if aggregate.latest_question_plan
                                else None,
                                Jsonb(aggregate.latest_evidence_graph.model_dump(mode="json"))
                                if aggregate.latest_evidence_graph
                                else None,
                                Jsonb(aggregate.idempotency_keys_seen),
                                Jsonb(aggregate.idempotency_payloads),
                                now_utc,
                                case_uuid,
                                expected_revision,
                            ),
                        )
                        updated_row = cur.fetchone()
                        if updated_row is None:
                            cur.execute(
                                "SELECT case_revision FROM public.business_cases WHERE id = %s",
                                (case_uuid,),
                            )
                            check = cur.fetchone()
                            if check is None:
                                raise NotFoundDomainError(
                                    f"Case '{aggregate.case_id}' was not found or is restricted."
                                )
                            raise RevisionConflictError(
                                expected_revision, int(check["case_revision"])
                            )
                        self._sync_document_extraction_dispositions(cur, aggregate)
                        self._sync_deterministic_outputs(
                            cur,
                            aggregate,
                            has_stage_c_schema=has_stage_c_schema,
                        )
                        self._sync_escalations_and_decisions(
                            cur,
                            aggregate,
                            actor,
                            has_phase6_schema=True,
                        )
                        self._sync_audit_logs(cur, aggregate, actor=actor)
                        return self._hydrate_case(cur, dict(updated_row))

                    cur.execute(
                        "SELECT * FROM public.business_cases WHERE id = %s",
                        (case_uuid,),
                    )
                    existing_row = cur.fetchone()
                    if existing_row is None:
                        raise NotFoundDomainError(
                            f"Case '{aggregate.case_id}' was not found or access is restricted."
                        )
                    self._sync_escalations_and_decisions(
                        cur,
                        aggregate,
                        actor,
                        has_phase6_schema=False,
                    )
                    self._sync_audit_logs(cur, aggregate, actor=actor)
                    cur.execute("SELECT * FROM public.business_cases WHERE id = %s", (case_uuid,))
                    return self._hydrate_case(cur, dict(cur.fetchone() or {}))

                cur.execute(
                    """
                    UPDATE public.business_cases
                    SET
                        preferred_language = %s,
                        status = %s,
                        evaluated_pathway_code = %s,
                        case_revision = %s,
                        latest_question_plan_json = %s,
                        latest_evidence_graph_json = %s,
                        idempotency_keys_seen_json = %s,
                        idempotency_payloads_json = %s,
                        updated_at = %s
                    WHERE id = %s AND case_revision = %s
                    RETURNING *
                    """,
                    (
                        aggregate.preferred_language,
                        aggregate.status,
                        aggregate.evaluated_pathway,
                        aggregate.case_revision,
                        Jsonb(aggregate.latest_question_plan.model_dump(mode="json"))
                        if aggregate.latest_question_plan
                        else None,
                        Jsonb(aggregate.latest_evidence_graph.model_dump(mode="json"))
                        if aggregate.latest_evidence_graph
                        else None,
                        Jsonb(aggregate.idempotency_keys_seen),
                        Jsonb(aggregate.idempotency_payloads),
                        now_utc,
                        case_uuid,
                        expected_revision,
                    ),
                )
                updated_row = cur.fetchone()
                if updated_row is None:
                    cur.execute(
                        "SELECT case_revision FROM public.business_cases WHERE id = %s",
                        (case_uuid,),
                    )
                    check = cur.fetchone()
                    if check is None:
                        raise NotFoundDomainError(
                            f"Case '{aggregate.case_id}' was not found or access is restricted."
                        )
                    raise RevisionConflictError(expected_revision, int(check["case_revision"]))

                self._sync_children(cur, aggregate, actor)
                return self._hydrate_case(cur, dict(updated_row))

    def list_reviewer_queue(
        self,
        *,
        principal: AuthPrincipal,
        status: str | None = None,
        trigger_reason: str | None = None,
        search: str | None = None,
    ) -> list[ReviewerQueueItem]:
        if principal.role not in {UserRole.REVIEWER, UserRole.ADMIN}:
            raise UnauthorizedActionError(
                "Only reviewers and administrators may access the escalation queue."
            )
        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with least_privilege_rls_transaction(
                conn,
                user_id=principal.user_id,
                role_claim="authenticated",
                app_role=principal.role.value,
            ) as cur:
                has_phase6_schema = self._has_phase6_schema(cur)
                reviewer_filter = (
                    _to_uuid(principal.user_id) if principal.role == UserRole.REVIEWER else None
                )
                search_pattern = f"%{search.strip()}%" if search and search.strip() else None
                query_params = (
                    reviewer_filter,
                    reviewer_filter,
                    status,
                    status,
                    trigger_reason,
                    trigger_reason,
                    search_pattern,
                    search_pattern,
                    search_pattern,
                    search_pattern,
                )
                if has_phase6_schema:
                    cur.execute(
                        """
                        SELECT
                            ec.id AS escalation_id,
                            ec.case_id,
                            bc.case_code,
                            bc.business_name,
                            bc.journey_code,
                            bc.preferred_language,
                            bc.status AS case_status,
                            bc.case_revision,
                            bc.evaluated_pathway_code,
                            ec.trigger_reason,
                            ec.summary,
                            ec.unresolved_items_json,
                            ec.status,
                            ec.assigned_reviewer_id,
                            ec.reviewer_notes,
                            ec.requested_questions_json,
                            ec.clarification_response,
                            ec.resolved_by,
                            ec.resolved_at,
                            ec.created_at,
                            ec.updated_at
                        FROM public.escalation_cases ec
                        JOIN public.business_cases bc ON bc.id = ec.case_id
                        WHERE (%s::uuid IS NULL OR ec.assigned_reviewer_id = %s::uuid)
                          AND (%s::text IS NULL OR ec.status = %s::text)
                          AND (%s::text IS NULL OR ec.trigger_reason = %s::text)
                          AND (
                              %s::text IS NULL
                              OR bc.case_code ILIKE %s::text
                              OR bc.business_name ILIKE %s::text
                              OR ec.summary ILIKE %s::text
                          )
                        ORDER BY ec.updated_at DESC
                        """,
                        query_params,
                    )
                else:
                    cur.execute(
                        """
                        SELECT
                            ec.id AS escalation_id,
                            ec.case_id,
                            bc.case_code,
                            bc.business_name,
                            bc.journey_code,
                            bc.preferred_language,
                            bc.status AS case_status,
                            bc.case_revision,
                            bc.evaluated_pathway_code,
                            ec.trigger_reason,
                            ec.summary,
                            ec.unresolved_items_json,
                            ec.status,
                            ec.assigned_reviewer_id,
                            ec.reviewer_notes,
                            '[]'::jsonb AS requested_questions_json,
                            NULL::text AS clarification_response,
                            NULL::uuid AS resolved_by,
                            NULL::timestamptz AS resolved_at,
                            ec.created_at,
                            ec.updated_at
                        FROM public.escalation_cases ec
                        JOIN public.business_cases bc ON bc.id = ec.case_id
                        WHERE (%s::uuid IS NULL OR ec.assigned_reviewer_id = %s::uuid)
                          AND (%s::text IS NULL OR ec.status = %s::text)
                          AND (%s::text IS NULL OR ec.trigger_reason = %s::text)
                          AND (
                              %s::text IS NULL
                              OR bc.case_code ILIKE %s::text
                              OR bc.business_name ILIKE %s::text
                              OR ec.summary ILIKE %s::text
                          )
                        ORDER BY ec.updated_at DESC
                        """,
                        query_params,
                    )
                rows = cur.fetchall()
                return [
                    ReviewerQueueItem(
                        escalation_id=str(r["escalation_id"]),
                        case_id=str(r["case_id"]),
                        case_code=str(r["case_code"]),
                        business_name=str(r["business_name"]),
                        journey_id=str(r["journey_code"]),
                        preferred_language=str(r["preferred_language"]),
                        case_status=str(r["case_status"]),
                        case_revision=int(r["case_revision"]),
                        evaluated_pathway=r.get("evaluated_pathway_code"),
                        trigger_reason=EscalationTriggerReason(str(r["trigger_reason"])),
                        summary=str(r["summary"]),
                        unresolved_items=list(r.get("unresolved_items_json") or []),
                        status=str(r["status"]),
                        assigned_reviewer_id=(
                            str(r["assigned_reviewer_id"])
                            if r.get("assigned_reviewer_id")
                            else None
                        ),
                        reviewer_notes=r.get("reviewer_notes"),
                        requested_questions=list(r.get("requested_questions_json") or []),
                        clarification_response=r.get("clarification_response"),
                        resolved_by=str(r["resolved_by"]) if r.get("resolved_by") else None,
                        resolved_at=r.get("resolved_at"),
                        created_at=r["created_at"],
                        updated_at=r["updated_at"],
                    )
                    for r in rows
                ]

    def verify_assignee_role(self, user_id: str, *, principal: AuthPrincipal) -> UserRole | None:
        """Verify target assignee exists in user_profiles and return their role."""
        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with least_privilege_rls_transaction(
                conn,
                user_id=principal.user_id,
                role_claim="authenticated",
                app_role=principal.role.value,
            ) as cur:
                cur.execute(
                    "SELECT role FROM public.user_profiles WHERE id = %s",
                    (_to_uuid(user_id),),
                )
                row = cur.fetchone()
                if not row:
                    return None
                return UserRole(str(row["role"]))

    def save_evaluation_run(
        self,
        run: EvaluationRunRecord,
        *,
        principal: AuthPrincipal,
    ) -> EvaluationRunRecord:
        """Persist an immutable Phase 7 evaluation run and its case outcomes."""
        actor = _require_principal(principal)
        if actor.role != UserRole.ADMIN:
            raise UnauthorizedActionError("Only administrators may record evaluation runs.")
        run_uuid = _to_uuid(run.run_id)
        metrics_bundle = {
            **run.metrics,
            "execution_mode": run.execution_mode,
            "dataset_version": run.dataset_version,
            "dataset_sha256": run.dataset_sha256,
            "git_commit_sha": run.git_commit_sha,
            "skipped_cases": run.skipped_cases,
            "pending_cases": run.pending_cases,
            "provider_error_cases": run.provider_error_cases,
        }
        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with least_privilege_rls_transaction(
                conn,
                user_id=actor.user_id,
                role_claim="authenticated",
                app_role=actor.role.value,
            ) as cur:
                self._ensure_self_profile(cur, actor)
                cur.execute(
                    """
                    INSERT INTO public.evaluation_runs (
                        id, run_label, suite_name, provider_config_json,
                        total_cases, passed_cases, failed_cases, metrics_json,
                        started_at, completed_at, triggered_by
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        run_uuid,
                        run.run_label,
                        run.suite_name,
                        Jsonb(run.provider_config),
                        run.total_cases,
                        run.passed_cases,
                        run.failed_cases,
                        Jsonb(metrics_bundle),
                        run.started_at,
                        run.completed_at,
                        _to_uuid(actor.user_id),
                    ),
                )
                for item in run.case_results:
                    case_res_uuid = _to_uuid(item.case_result_id or str(uuid.uuid4()))
                    actual_payload = {
                        "eval_status": item.status,
                        **item.actual_output,
                    }
                    cur.execute(
                        """
                        INSERT INTO public.evaluation_case_results (
                            id, run_id, scenario_code, scenario_category,
                            passed, latency_ms, token_usage_json,
                            estimated_cost_usd, actual_output_json, failure_reason
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            case_res_uuid,
                            run_uuid,
                            item.scenario_code,
                            item.scenario_category,
                            item.passed,
                            item.latency_ms,
                            Jsonb(item.token_usage),
                            item.estimated_cost_usd,
                            Jsonb(actual_payload),
                            item.failure_reason,
                        ),
                    )
        return self.get_evaluation_run(run.run_id, principal=actor)

    @staticmethod
    def _hydrate_eval_run(
        row: dict[str, Any],
        case_rows: list[dict[str, Any]],
    ) -> EvaluationRunRecord:
        metrics_raw = dict(row.get("metrics_json") or {})
        outcomes: list[EvaluationCaseOutcome] = []
        for cr in case_rows:
            actual_raw = dict(cr.get("actual_output_json") or {})
            status_val = str(actual_raw.pop("eval_status", "passed" if cr["passed"] else "failed"))
            outcomes.append(
                EvaluationCaseOutcome(
                    case_result_id=str(cr["id"]),
                    scenario_code=str(cr["scenario_code"]),
                    scenario_category=str(cr["scenario_category"]),
                    passed=bool(cr["passed"]),
                    status=status_val,
                    latency_ms=cr.get("latency_ms"),
                    token_usage=dict(cr.get("token_usage_json") or {}),
                    estimated_cost_usd=(
                        float(cr["estimated_cost_usd"])
                        if cr.get("estimated_cost_usd") is not None
                        else None
                    ),
                    actual_output=actual_raw,
                    failure_reason=cr.get("failure_reason"),
                )
            )
        return EvaluationRunRecord(
            run_id=str(row["id"]),
            run_label=str(row["run_label"]),
            suite_name=str(row["suite_name"]),
            execution_mode=str(metrics_raw.get("execution_mode", "offline_deterministic")),
            dataset_version=metrics_raw.get("dataset_version"),
            dataset_sha256=metrics_raw.get("dataset_sha256"),
            git_commit_sha=metrics_raw.get("git_commit_sha"),
            provider_config=dict(row.get("provider_config_json") or {}),
            total_cases=int(row["total_cases"]),
            passed_cases=int(row["passed_cases"]),
            failed_cases=int(row["failed_cases"]),
            skipped_cases=int(metrics_raw.get("skipped_cases", 0)),
            pending_cases=int(metrics_raw.get("pending_cases", 0)),
            provider_error_cases=int(metrics_raw.get("provider_error_cases", 0)),
            metrics=metrics_raw,
            case_results=outcomes,
            started_at=row["started_at"],
            completed_at=row.get("completed_at"),
            triggered_by=str(row["triggered_by"]) if row.get("triggered_by") else None,
        )

    def list_evaluation_runs(
        self,
        *,
        principal: AuthPrincipal,
        limit: int = 25,
    ) -> list[EvaluationRunRecord]:
        """List persisted evaluation runs strictly for authorized reviewer/admin roles."""
        actor = _require_principal(principal)
        if actor.role not in {UserRole.REVIEWER, UserRole.ADMIN}:
            raise UnauthorizedActionError(
                "Only reviewers and administrators may view evaluation runs."
            )
        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with least_privilege_rls_transaction(
                conn,
                user_id=actor.user_id,
                role_claim="authenticated",
                app_role=actor.role.value,
            ) as cur:
                cur.execute(
                    """
                    SELECT * FROM public.evaluation_runs
                    ORDER BY started_at DESC
                    LIMIT %s
                    """,
                    (max(1, min(100, int(limit))),),
                )
                run_rows = cur.fetchall()
                results: list[EvaluationRunRecord] = []
                for rr in run_rows:
                    cur.execute(
                        """
                        SELECT * FROM public.evaluation_case_results
                        WHERE run_id = %s
                        ORDER BY created_at ASC, scenario_code ASC
                        """,
                        (rr["id"],),
                    )
                    case_rows = cur.fetchall()
                    results.append(self._hydrate_eval_run(rr, case_rows))
                return results

    def get_evaluation_run(
        self,
        run_id: str,
        *,
        principal: AuthPrincipal,
    ) -> EvaluationRunRecord:
        """Fetch one persisted evaluation run including per-case outcomes."""
        actor = _require_principal(principal)
        if actor.role not in {UserRole.REVIEWER, UserRole.ADMIN}:
            raise UnauthorizedActionError(
                "Only reviewers and administrators may inspect evaluation runs."
            )
        run_uuid = _to_uuid(run_id)
        with pooled_tls_connection(self._settings, use_app_runtime=True) as conn:
            with least_privilege_rls_transaction(
                conn,
                user_id=actor.user_id,
                role_claim="authenticated",
                app_role=actor.role.value,
            ) as cur:
                cur.execute(
                    "SELECT * FROM public.evaluation_runs WHERE id = %s",
                    (run_uuid,),
                )
                rr = cur.fetchone()
                if not rr:
                    raise NotFoundDomainError(f"Evaluation run '{run_id}' was not found.")
                cur.execute(
                    """
                    SELECT * FROM public.evaluation_case_results
                    WHERE run_id = %s
                    ORDER BY created_at ASC, scenario_code ASC
                    """,
                    (run_uuid,),
                )
                case_rows = cur.fetchall()
                return self._hydrate_eval_run(rr, case_rows)
