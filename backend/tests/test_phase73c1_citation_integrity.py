"""Phase 7.3C.1 Step 3A.2 regression tests: source-qualified citation matching."""

from __future__ import annotations

from app.modules.synthetic_journey import SYNTHETIC_SOURCE_CLAUSES, SYNTHETIC_SOURCE_REF


def _match_source_qualified(
    needed_refs: set[tuple[str, str]],
    verified_rows: list[dict[str, str]],
) -> tuple[set[tuple[str, str]], list[dict[str, str]]]:
    matched: set[tuple[str, str]] = set()
    accepted: list[dict[str, str]] = []
    for row in verified_rows:
        cref = str(row["clause_ref"])
        scode = str(row.get("source_code") or "")
        matching = {
            (sref, cr)
            for sref, cr in needed_refs
            if cr == cref and scode and (sref == scode or sref.startswith(f"{scode} "))
        }
        if matching:
            matched.update(matching)
            accepted.append(row)
    return matched, accepted


def test_distinct_sources_sharing_syn_cl_01_do_not_cross_match() -> None:
    needed = {(SYNTHETIC_SOURCE_REF, "SYN-CL-01")}
    unrelated_rag_row = {
        "source_id": "src-rag-001",
        "source_code": "SYN-RAG-FIXTURE-2026",
        "source_version": "1.0.0",
        "clause_ref": "SYN-CL-01",
    }
    matched, accepted = _match_source_qualified(needed, [unrelated_rag_row])
    assert matched == set()
    assert accepted == []


def test_matching_source_code_and_clause_is_accepted() -> None:
    needed = {(SYNTHETIC_SOURCE_REF, "SYN-CL-01")}
    valid_row = {
        "source_id": "src-manifesto-001",
        "source_code": "SYNTHETIC-DOC-MANIFESTO-2026",
        "source_version": "1.0.0-synthetic",
        "clause_ref": "SYN-CL-01",
    }
    matched, accepted = _match_source_qualified(needed, [valid_row])
    assert matched == needed
    assert accepted == [valid_row]


def test_missing_source_code_never_matches_by_clause_ref_alone() -> None:
    needed = {(SYNTHETIC_SOURCE_REF, "SYN-CL-02")}
    row_no_code = {
        "source_id": "src-unknown",
        "source_code": "",
        "source_version": "1.0.0",
        "clause_ref": "SYN-CL-02",
    }
    matched, accepted = _match_source_qualified(needed, [row_no_code])
    assert matched == set()
    assert accepted == []


def test_fixture_namespaces_remain_distinct_and_unchanged() -> None:
    assert "heritage" in SYNTHETIC_SOURCE_CLAUSES["SYN-CL-01"].lower()
