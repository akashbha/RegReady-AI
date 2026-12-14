"""CitationGuard: strict source, version, page, clause & supporting-span verification."""

from __future__ import annotations

import re
from enum import StrEnum

from pydantic import BaseModel, Field

from app.modules.knowledge_engine.retrieval import RetrievedClauseItem
from app.modules.knowledge_engine.source_vault import SourceEnvironmentClass, SourceReviewStatus


class StatementClassification(StrEnum):
    """Distinguishes verbatim regulatory quotes, plain paraphrases, and rule outputs."""

    EXACT_QUOTE = "exact_quote"
    PLAIN_LANGUAGE_PARAPHRASE = "plain_language_paraphrase"
    DETERMINISTIC_RULE_CONCLUSION = "deterministic_rule_conclusion"


class CitationClaim(BaseModel):
    """Candidate regulatory citation emitted alongside an explanation."""

    claim_text: str
    classification: StatementClassification = StatementClassification.PLAIN_LANGUAGE_PARAPHRASE
    source_id: str
    source_version: str
    page_number: int = Field(ge=1)
    clause_ref: str
    supporting_span: str = Field(min_length=4)


class RejectedCitationRecord(BaseModel):
    """Audit record explaining why CitationGuard blocked an ungrounded citation."""

    citation: CitationClaim
    reason: str


class SourceConflictWarning(BaseModel):
    """Detected disagreement between active permitted source passages."""

    topic_key: str
    clause_a_ref: str
    clause_b_ref: str
    description: str


class CitationGuardResult(BaseModel):
    """Final verified output enforcing zero invented citations or silent conflict resolution."""

    valid_citations: list[CitationClaim] = Field(default_factory=list)
    rejected_citations: list[RejectedCitationRecord] = Field(default_factory=list)
    source_conflicts: list[SourceConflictWarning] = Field(default_factory=list)
    source_conflict_detected: bool = False
    suppressed: bool = False
    suppression_reason: str | None = None
    verified_explanation: str = ""


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def _span_supported_in_clause(span: str, clause_text: str) -> bool:
    norm_span = _normalize_ws(span)
    norm_clause = _normalize_ws(clause_text)
    if not norm_span or len(norm_span) < 4:
        return False
    if norm_span in norm_clause:
        return True
    # Also accept dense contiguous 4+ token normalized phrase overlap
    span_tokens = [t for t in re.findall(r"[\w.-]+|[\u0900-\u097f]+|[\u0c80-\u0cff]+", norm_span)]
    clause_tokens = set(re.findall(r"[\w.-]+|[\u0900-\u097f]+|[\u0c80-\u0cff]+", norm_clause))
    if len(span_tokens) >= 4:
        overlap = sum(1 for t in span_tokens if t in clause_tokens) / float(len(span_tokens))
        return overlap >= 0.85
    return False


_THRESHOLD_VAL_RE = re.compile(
    r"(?:INR|Rs\.?)\s*([\d,]+(?:\.\d+)?)\s*(lakh|crore)?|(\d+(?:\.\d+)?)\s*(lakh|crore|employees)",
    re.IGNORECASE,
)


class CitationGuard:
    """Rejects ungrounded citations, detects source conflicts, and suppresses unsafe claims."""

    @staticmethod
    def detect_active_source_conflicts(
        retrieved: list[RetrievedClauseItem],
    ) -> list[SourceConflictWarning]:
        """Flag disagreements when active retrieved clauses state differing threshold quantities."""
        conflicts: list[SourceConflictWarning] = []
        by_topic: dict[str, list[tuple[str, str]]] = {}
        for item in retrieved:
            txt = item.chunk.clause_text
            low = txt.lower()
            topic = None
            if "turnover" in low:
                topic = "annual_turnover_inr"
            elif "employee" in low:
                topic = "employee_count"
            if not topic:
                continue
            nums = [
                f"{m.group(1) or m.group(3)} {m.group(2) or m.group(4) or ''}".strip().lower()
                for m in _THRESHOLD_VAL_RE.finditer(txt)
            ]
            if nums:
                joined_nums = ",".join(sorted(set(nums)))
                by_topic.setdefault(topic, []).append((item.chunk.clause_ref, joined_nums))

        for topic, entries in by_topic.items():
            if len(entries) >= 2:
                distinct = {val for _, val in entries}
                if len(distinct) > 1:
                    conflicts.append(
                        SourceConflictWarning(
                            topic_key=topic,
                            clause_a_ref=entries[0][0],
                            clause_b_ref=entries[1][0],
                            description=(
                                f"Active source conflict on '{topic}': {entries[0][0]} "
                                f"specifies ({entries[0][1]}) while {entries[1][0]} "
                                f"specifies ({entries[1][1]})."
                            ),
                        )
                    )
        return conflicts

    @classmethod
    def validate(
        cls,
        *,
        proposed_explanation: str,
        proposed_citations: list[CitationClaim],
        retrieved: list[RetrievedClauseItem],
        expected_env: SourceEnvironmentClass,
    ) -> CitationGuardResult:
        """Verify every citation against retrieved clauses and guard against hallucination."""
        lookup: dict[tuple[str, str], RetrievedClauseItem] = {
            (r.chunk.source_id, r.chunk.clause_ref): r for r in retrieved
        }
        # Also allow lookup by source_code when callers map source_id <-> source_code
        by_code_lookup: dict[tuple[str, str], RetrievedClauseItem] = {
            (r.source.source_code, r.chunk.clause_ref): r for r in retrieved
        }

        valid: list[CitationClaim] = []
        rejected: list[RejectedCitationRecord] = []

        for cit in proposed_citations:
            match = lookup.get((cit.source_id, cit.clause_ref)) or by_code_lookup.get(
                (cit.source_id, cit.clause_ref)
            )
            if match is None:
                rejected.append(
                    RejectedCitationRecord(
                        citation=cit,
                        reason="Cited source_id or clause_ref does not exist in retrieved results.",
                    )
                )
                continue
            if match.source.review_status != SourceReviewStatus.ACTIVE:
                rejected.append(
                    RejectedCitationRecord(
                        citation=cit,
                        reason=f"Source status '{match.source.review_status.value}' is not active.",
                    )
                )
                continue
            if match.source.environment_classification != expected_env:
                rejected.append(
                    RejectedCitationRecord(
                        citation=cit,
                        reason="Cross-environment source citation blocked.",
                    )
                )
                continue
            if match.source.version_label != cit.source_version:
                rejected.append(
                    RejectedCitationRecord(
                        citation=cit,
                        reason=(
                            f"Version mismatch: cited '{cit.source_version}', "
                            f"active retrieved version is '{match.source.version_label}'."
                        ),
                    )
                )
                continue
            if match.chunk.page_number != cit.page_number:
                rejected.append(
                    RejectedCitationRecord(
                        citation=cit,
                        reason=(
                            f"Page mismatch: cited page {cit.page_number}, "
                            f"clause belongs to page {match.chunk.page_number}."
                        ),
                    )
                )
                continue
            if not _span_supported_in_clause(cit.supporting_span, match.chunk.clause_text):
                rejected.append(
                    RejectedCitationRecord(
                        citation=cit,
                        reason="Cited supporting_span could not be grounded in passage text.",
                    )
                )
                continue
            if (
                cit.classification == StatementClassification.EXACT_QUOTE
                and _normalize_ws(cit.supporting_span) not in _normalize_ws(match.chunk.clause_text)
            ):
                rejected.append(
                    RejectedCitationRecord(
                        citation=cit,
                        reason=(
                            "Exact-quote classification failed literal normalized "
                            "substring match."
                        ),
                    )
                )
                continue
            valid.append(cit)

        conflicts = cls.detect_active_source_conflicts(retrieved)
        if conflicts:
            return CitationGuardResult(
                valid_citations=valid,
                rejected_citations=rejected,
                source_conflicts=conflicts,
                source_conflict_detected=True,
                suppressed=True,
                suppression_reason=(
                    "Active source passages contain conflicting requirements; manual review or "
                    "clarification is required rather than selecting one silently."
                ),
                verified_explanation=(
                    "Clarification required: active source clauses disagree ("
                    + "; ".join(c.description for c in conflicts)
                    + ")."
                ),
            )

        if not valid:
            return CitationGuardResult(
                valid_citations=[],
                rejected_citations=rejected,
                source_conflicts=[],
                source_conflict_detected=False,
                suppressed=True,
                suppression_reason=(
                    "No valid source-grounded citations support this regulatory explanation."
                ),
                verified_explanation=(
                    "Insufficient grounded source evidence found in active permitted sources. "
                    "Please verify source documents or request human clarification."
                ),
            )

        return CitationGuardResult(
            valid_citations=valid,
            rejected_citations=rejected,
            source_conflicts=[],
            source_conflict_detected=False,
            suppressed=False,
            verified_explanation=proposed_explanation.strip(),
        )
