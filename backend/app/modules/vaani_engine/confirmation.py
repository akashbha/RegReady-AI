"""Voice Fact Confirmation Engine: critical readback, confirmation, correction, and rejection."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.core.exceptions import DomainValidationError, RevisionConflictError
from app.modules.business_context import (
    ConfirmationStatus,
    FactSchemaDefinition,
    FactUpdateInput,
    FactVerificationStatus,
)
from app.modules.vaani_engine.extraction import (
    CandidateExtractionStatus,
    CandidateFactRecord,
)


class CandidateConfirmationItem(BaseModel):
    """Single confirm, correct, or reject instruction bound to candidate_id."""

    candidate_id: str
    action: Literal["confirm", "correct", "reject"]
    corrected_value: Any = None
    correction_reason: str | None = None


class CandidateConfirmationResult(BaseModel):
    """Summary of processed confirmations, corrections, and rejections."""

    confirmed_fact_keys: list[str] = Field(default_factory=list)
    corrected_fact_keys: list[str] = Field(default_factory=list)
    rejected_candidate_ids: list[str] = Field(default_factory=list)
    fact_updates: list[FactUpdateInput] = Field(default_factory=list)


def format_readback_confirmation(
    candidates: list[CandidateFactRecord],
    language_code: str,
) -> str:
    """Generate reviewed localized readback string explicitly listing every value to confirm."""
    active = [
        c
        for c in candidates
        if c.confirmation_state == "unconfirmed" and c.normalized_value is not None
    ]
    ambiguous = [
        c
        for c in candidates
        if c.confirmation_state == "unconfirmed" and c.normalized_value is None
    ]

    if not active and not ambiguous:
        return ""

    parts: list[str] = []
    for c in active:
        unit_str = f" {c.units}" if c.units else ""
        parts.append(f"{c.field_id}: {c.normalized_value}{unit_str}")
    summary_text = "; ".join(parts)

    if language_code == "hi-IN":
        msg = f"कृपया इन मानों की पुष्टि करें: {summary_text}. " if summary_text else ""
        if ambiguous:
            amb_fields = ", ".join(c.field_id for c in ambiguous)
            msg += f"अस्पष्ट जानकारी के लिए सटीक मान बताएं: {amb_fields}."
        return msg.strip()

    if language_code == "kn-IN":
        msg = f"ದಯವಿಟ್ಟು ಈ ಮೌಲ್ಯಗಳನ್ನು ದೃಢೀಕರಿಸಿ: {summary_text}. " if summary_text else ""
        if ambiguous:
            amb_fields = ", ".join(c.field_id for c in ambiguous)
            msg += f"ದಯವಿಟ್ಟು ನಿಖರ ಮೌಲ್ಯವನ್ನು ಸ್ಪಷ್ಟಪಡಿಸಿ: {amb_fields}."
        return msg.strip()

    msg = f"Please confirm these extracted values: {summary_text}. " if summary_text else ""
    if ambiguous:
        amb_fields = ", ".join(c.field_id for c in ambiguous)
        msg += f"Please provide an exact value to clarify: {amb_fields}."
    return msg.strip()


class VoiceConfirmationEngine:
    """Enforces safe candidate-to-confirmed transitions tied to revision and presentation."""

    @staticmethod
    def resolve_confirmations(
        *,
        pending_candidates: list[CandidateFactRecord],
        items: list[CandidateConfirmationItem],
        fact_schemas: dict[str, FactSchemaDefinition],
        case_revision: int,
        expected_revision: int,
        presented_candidate_ids: list[str] | None = None,
    ) -> CandidateConfirmationResult:
        """Validate candidate confirmations/corrections/rejections safely."""
        if case_revision != expected_revision:
            raise RevisionConflictError(expected_revision, case_revision)

        if not items:
            raise DomainValidationError(
                "At least one explicit candidate action is required.",
                code="empty_confirmation_request",
            )

        by_id = {c.candidate_id: c for c in pending_candidates}

        # Group confirmation guard: if confirming multiple items at once, all must have been
        # explicitly presented in presented_candidate_ids.
        confirm_ids = [i.candidate_id for i in items if i.action == "confirm"]
        if len(confirm_ids) > 1:
            if not presented_candidate_ids or not set(confirm_ids).issubset(
                set(presented_candidate_ids)
            ):
                raise DomainValidationError(
                    "Group confirmation is allowed only when all confirmed candidate IDs "
                    "were explicitly presented to the user.",
                    code="unpresented_group_confirmation",
                )

        confirmed_keys: list[str] = []
        corrected_keys: list[str] = []
        rejected_ids: list[str] = []
        updates: list[FactUpdateInput] = []

        for idx, action_item in enumerate(items):
            cand = by_id.get(action_item.candidate_id)
            if cand is None:
                raise DomainValidationError(
                    f"Candidate '{action_item.candidate_id}' does not exist.",
                    code="candidate_not_found",
                )

            if cand.confirmation_state != "unconfirmed":
                raise DomainValidationError(
                    f"Candidate '{cand.candidate_id}' is already '{cand.confirmation_state}' "
                    "and cannot be confirmed again.",
                    code="duplicate_or_resolved_candidate",
                )

            if cand.source_case_revision != case_revision:
                raise RevisionConflictError(cand.source_case_revision, case_revision)

            schema = fact_schemas.get(cand.field_id)
            if schema is None:
                raise DomainValidationError(f"Unknown fact schema '{cand.field_id}'.")

            if action_item.action == "reject":
                cand.confirmation_state = "rejected"
                cand.extraction_status = CandidateExtractionStatus.REJECTED
                rejected_ids.append(cand.candidate_id)
                continue

            if action_item.action == "confirm":
                if (
                    cand.extraction_status
                    == CandidateExtractionStatus.AMBIGUOUS_NEEDS_CLARIFICATION
                ):
                    raise DomainValidationError(
                        f"Ambiguous candidate '{cand.field_id}' cannot be blindly confirmed; "
                        "provide an exact corrected value instead.",
                        code="ambiguous_candidate_requires_correction",
                    )
                if cand.normalized_value is None:
                    raise DomainValidationError(
                        f"Candidate '{cand.field_id}' has no normalized value to confirm."
                    )
                cand.confirmation_state = "confirmed"
                cand.extraction_status = CandidateExtractionStatus.CONFIRMED
                confirmed_keys.append(cand.field_id)

                conf_status = (
                    ConfirmationStatus.CONFIRMED_NEGATIVE
                    if cand.normalized_value is False
                    else ConfirmationStatus.CONFIRMED
                )
                updates.append(
                    FactUpdateInput(
                        fact_key=cand.field_id,
                        value=cand.normalized_value,
                        source_evidence_ref=f"turn:{cand.source_turn_id}",
                        source_type="user_voice",
                        confirmation_status=conf_status,
                        # User voice confirmation never promotes to documentary evidence_supported
                        verification_status=FactVerificationStatus.USER_CONFIRMED,
                        correction_reason=(
                            f"Confirmed extracted candidate {cand.candidate_id} "
                            f"(span: '{cand.transcript_evidence_span}')"
                        ),
                    )
                )
                continue

            # action_item.action == "correct"
            if action_item.corrected_value is None:
                raise DomainValidationError(
                    f"Correction for '{cand.field_id}' must supply corrected_value."
                )
            cand.confirmation_state = "corrected"
            cand.extraction_status = CandidateExtractionStatus.CORRECTED
            corrected_keys.append(cand.field_id)
            conf_status = (
                ConfirmationStatus.CONFIRMED_NEGATIVE
                if action_item.corrected_value is False
                else ConfirmationStatus.CONFIRMED
            )
            updates.append(
                FactUpdateInput(
                    fact_key=cand.field_id,
                    value=action_item.corrected_value,
                    source_evidence_ref=f"turn:{cand.source_turn_id}",
                    source_type="user_edit",
                    confirmation_status=conf_status,
                    verification_status=FactVerificationStatus.USER_CONFIRMED,
                    correction_reason=action_item.correction_reason
                    or (
                        f"User corrected extracted candidate {cand.candidate_id} "
                        f"(original raw: '{cand.raw_extracted_value}')"
                    ),
                )
            )
            _ = idx

        return CandidateConfirmationResult(
            confirmed_fact_keys=confirmed_keys,
            corrected_fact_keys=corrected_keys,
            rejected_candidate_ids=rejected_ids,
            fact_updates=updates,
        )
