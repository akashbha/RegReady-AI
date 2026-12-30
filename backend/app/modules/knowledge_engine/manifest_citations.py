"""Exact SourceVault binding for the current non-official deterministic manifest.

The older RAG fixture is a separate source, not evidence for these rule clauses.
No mapping is inferred from a similar clause identifier or from semantic ranking.
"""

from __future__ import annotations

from app.modules.knowledge_engine import (
    CitationClaim,
    CitationGuard,
    PermittedUseClass,
    RegulatorySourceRecord,
    RetrievalQueryFilter,
    RetrievedClauseItem,
    SourceClauseChunk,
    SourceEnvironmentClass,
    StatementClassification,
    compute_sha256_hex,
    is_eligible_source,
)
from app.modules.rules_engine.evaluator import RuleManifest
from app.modules.synthetic_journey import (
    SYNTHETIC_JOURNEY_ID,
    SYNTHETIC_JOURNEY_VERSION,
    SYNTHETIC_SOURCE_CLAUSES,
    SYNTHETIC_SOURCE_REF,
)

MANIFEST_SOURCE_CODE = "SYNTHETIC-DOC-MANIFESTO-2026"
MANIFEST_SOURCE_VERSION = "1.0.0-synthetic"


def supports_manifest(manifest: RuleManifest) -> bool:
    """Only the explicitly bound, unchanged synthetic ruleset is supported."""
    return (
        manifest.is_synthetic
        and manifest.environment_classification.value == "synthetic_dev"
        and manifest.journey_id == SYNTHETIC_JOURNEY_ID
        and manifest.journey_version == SYNTHETIC_JOURNEY_VERSION
        and manifest.ruleset_id == "RULESET-SYN-2026"
        and manifest.ruleset_version == "1.0.0"
        and all(
            rule.source_reference == SYNTHETIC_SOURCE_REF
            and rule.clause_reference in SYNTHETIC_SOURCE_CLAUSES
            for rule in manifest.rules
        )
    )


def manifest_source_text() -> str:
    """Canonical raw-text payload for the normal SourceVault ingest/review/activate flow."""
    return "\n\n".join(
        f"{ref}: {body}" for ref, body in SYNTHETIC_SOURCE_CLAUSES.items()
    )


def has_manifest_identity(source: RegulatorySourceRecord) -> bool:
    return (
        source.source_code == MANIFEST_SOURCE_CODE
        and source.version_label == MANIFEST_SOURCE_VERSION
        and source.is_synthetic
        and source.journey_code == SYNTHETIC_JOURNEY_ID
        and source.permitted_use == PermittedUseClass.SYNTHETIC_DEV
        and source.environment_classification == SourceEnvironmentClass.SYNTHETIC_DEV
    )


def source_matches_manifest(
    source: RegulatorySourceRecord, flt: RetrievalQueryFilter
) -> bool:
    return (
        has_manifest_identity(source)
        and flt.environment_classification == SourceEnvironmentClass.SYNTHETIC_DEV
        and is_eligible_source(source, flt)
    )


def _matches_clause(
    source: RegulatorySourceRecord, chunk: SourceClauseChunk, ref: str, body: str
) -> bool:
    return (
        chunk.source_id == source.source_id
        and chunk.source_code == source.source_code
        and chunk.source_version == source.version_label
        and chunk.clause_ref == ref
        and bool(chunk.clause_id)
        and " ".join(chunk.clause_text.split()) == f"{ref}: {body}"
        and chunk.clause_hash == compute_sha256_hex(chunk.clause_text.encode("utf-8"))
    )


def has_complete_manifest_content(
    source: RegulatorySourceRecord, chunks: list[SourceClauseChunk]
) -> bool:
    """Validate a full manifest independently of its draft/review/active lifecycle."""
    expected = SYNTHETIC_SOURCE_CLAUSES
    return (
        has_manifest_identity(source)
        and len(chunks) == len(expected)
        and len({c.clause_id for c in chunks}) == len(expected)
        and {c.clause_ref for c in chunks} == set(expected)
        and all(_matches_clause(source, c, c.clause_ref, expected[c.clause_ref]) for c in chunks)
    )


def verified_manifest_clauses(
    *,
    source: RegulatorySourceRecord,
    chunks: list[SourceClauseChunk],
    flt: RetrievalQueryFilter,
) -> list[RetrievedClauseItem]:
    """Verify exact text, hash, and ownership; reject missing or ambiguous clause IDs."""
    if not source_matches_manifest(source, flt):
        return []
    verified: list[RetrievedClauseItem] = []
    for ref, body in SYNTHETIC_SOURCE_CLAUSES.items():
        matches = [chunk for chunk in chunks if chunk.clause_ref == ref]
        if len(matches) != 1:
            continue
        chunk = matches[0]
        if not _matches_clause(source, chunk, ref, body):
            continue
        item = RetrievedClauseItem(
            source=source, chunk=chunk, rank=len(verified) + 1,
            retrieval_method="exact_manifest_binding",
        )
        # Validate an exact passage independently: different conditions within this
        # fixed manifest are not competing source claims about the same rule.
        guard = CitationGuard.validate(
            proposed_explanation=chunk.clause_text,
            proposed_citations=[
                CitationClaim(
                    claim_text=chunk.clause_text,
                    classification=StatementClassification.EXACT_QUOTE,
                    source_id=source.source_id,
                    source_version=source.version_label,
                    page_number=chunk.page_number,
                    clause_ref=ref,
                    supporting_span=chunk.clause_text,
                )
            ],
            retrieved=[item],
            expected_env=flt.environment_classification,
        )
        if guard.valid_citations and not guard.suppressed:
            verified.append(item)
    return verified
