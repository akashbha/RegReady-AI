"""Regression coverage of actual canonical source resolution (not test-only matching)."""

import pytest

from app.core.security import AuthPrincipal, UserRole
from app.modules.knowledge_engine import (
    RetrievalQueryFilter,
    SourceReviewStatus,
    compute_sha256_hex,
)
from app.modules.knowledge_engine.manifest_citations import (
    MANIFEST_SOURCE_CODE,
    manifest_source_text,
    verified_manifest_clauses,
)
from app.modules.synthetic_journey import (
    SYNTHETIC_SOURCE_CLAUSES,
    build_synthetic_rule_manifest,
)
from app.repositories.knowledge_repo import (
    InMemoryDevKnowledgeRepository,
    seed_synthetic_manifest_source_if_missing,
)

ADMIN = AuthPrincipal(
    user_id="00000000-0000-4000-8000-000000000001", role=UserRole.ADMIN
)


@pytest.fixture
def canonical():
    repo = InMemoryDevKnowledgeRepository()
    manifest = build_synthetic_rule_manifest()
    seed_synthetic_manifest_source_if_missing(repo, manifest=manifest)
    source = repo.list_sources(principal=ADMIN)[0]
    return repo, source, repo.list_clauses(source_id=source.source_id, principal=ADMIN)


def test_seed_is_idempotent_and_exact(canonical):
    repo, source, chunks = canonical
    seed_synthetic_manifest_source_if_missing(repo, manifest=build_synthetic_rule_manifest())
    assert [s.source_id for s in repo.list_sources(principal=ADMIN)] == [source.source_id]
    assert source.source_code == MANIFEST_SOURCE_CODE
    assert source.checksum_sha256 == compute_sha256_hex(manifest_source_text().encode("utf-8"))
    verified = verified_manifest_clauses(
        source=source, chunks=chunks, flt=RetrievalQueryFilter()
    )
    assert {item.chunk.clause_ref for item in verified} == set(SYNTHETIC_SOURCE_CLAUSES)


@pytest.mark.parametrize(
    "update",
    [
        {"source_code": "SYNTHETIC-MSME-REG-2026"},
        {"version_label": "2.0.0-synthetic"},
        {"review_status": SourceReviewStatus.DRAFT},
        {"review_status": SourceReviewStatus.SUPERSEDED},
    ],
)
def test_source_identity_or_lifecycle_mismatch(canonical, update):
    _, source, chunks = canonical
    assert not verified_manifest_clauses(
        source=source.model_copy(update=update), chunks=chunks, flt=RetrievalQueryFilter()
    )


@pytest.mark.parametrize("defect", ["owner", "version", "code", "text", "hash", "duplicate"])
def test_corrupt_or_ambiguous_chunk_cannot_prove_rule(canonical, defect):
    _, source, chunks = canonical
    target = next(c for c in chunks if c.clause_ref == "SYN-CL-03")
    modified = [c for c in chunks if c.clause_id != target.clause_id]
    if defect == "duplicate":
        modified.extend([target, target.model_copy(update={"clause_id": "other"})])
    else:
        altered_text = target.clause_text.replace("> 10", "> 20")
        update = {
            "owner": {"source_id": "wrong-owner"},
            "version": {"source_version": "wrong-version"},
            "code": {"source_code": "wrong-code"},
            "text": {
                "clause_text": altered_text,
                "clause_hash": compute_sha256_hex(altered_text.encode("utf-8")),
            },
            "hash": {"clause_hash": "0" * 64},
        }[defect]
        modified.append(target.model_copy(update=update))
    result = verified_manifest_clauses(
        source=source, chunks=modified, flt=RetrievalQueryFilter()
    )
    assert {r.chunk.clause_ref for r in result} == set(SYNTHETIC_SOURCE_CLAUSES) - {"SYN-CL-03"}
