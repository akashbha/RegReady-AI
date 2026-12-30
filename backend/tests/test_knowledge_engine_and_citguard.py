"""Offline Stage C tests for SourceVault, PyMuPDF chunking, embeddings, RAG & CitationGuard."""

from __future__ import annotations

import math
from datetime import date, timedelta

import jwt
import pymupdf
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.core.config import Settings, get_settings
from app.core.exceptions import DomainValidationError
from app.main import create_app
from app.modules.knowledge_engine import (
    EXPECTED_PGVECTOR_DIMENSION,
    CitationClaim,
    CitationGuard,
    LocalHybridRetriever,
    PermittedUseClass,
    RegulatorySourceRecord,
    RetrievalMode,
    RetrievalQueryFilter,
    SourceClauseChunk,
    SourceEnvironmentClass,
    SourceReviewStatus,
    StatementClassification,
    build_synthetic_regulatory_pdf_bytes,
    chunk_regulatory_document,
    compute_sha256_hex,
    parse_pdf_document,
    validate_embedding_vector,
)
from app.repositories import reset_dev_memory_repository
from app.repositories.knowledge_repo import reset_dev_memory_knowledge_repository


def _unit_vec(index: int, dim: int = EXPECTED_PGVECTOR_DIMENSION) -> list[float]:
    v = [0.0] * dim
    v[index] = 1.0
    return v


def _make_source(
    *,
    source_code: str = "SYNTHETIC-MSME-REG-2026",
    version_label: str = "1.0.0-synthetic",
    status: SourceReviewStatus = SourceReviewStatus.ACTIVE,
    env: SourceEnvironmentClass = SourceEnvironmentClass.SYNTHETIC_DEV,
    permitted_use: PermittedUseClass = PermittedUseClass.SYNTHETIC_DEV,
    is_synthetic: bool = True,
    effective_date: date | None = None,
    checksum_seed: bytes = b"seed-a",
) -> RegulatorySourceRecord:
    return RegulatorySourceRecord(
        source_code=source_code,
        title="Test Source Fixture",
        issuing_authority="RegReady Fixture Board",
        version_label=version_label,
        checksum_sha256=compute_sha256_hex(checksum_seed),
        permitted_use=permitted_use,
        review_status=status,
        journey_code="SYNTHETIC-MSME-REG-2026",
        environment_classification=env,
        is_synthetic=is_synthetic,
        effective_date=effective_date,
        created_by="00000000-0000-4000-8000-000000000001",
    )


def _stage_c_client(organizer_confirmed: bool = False) -> tuple[TestClient, str, str]:
    reset_dev_memory_repository()
    reset_dev_memory_knowledge_repository()
    signing_key = "stage-c-offline-test-signing-key-32b"
    settings = Settings(
        _env_file=None,
        app_env="test",
        dev_repository_mode="memory",
        synthetic_fixtures_enabled=not organizer_confirmed,
        organizer_journey_confirmed=organizer_confirmed,
        supabase_url="",
        supabase_jwt_secret=SecretStr(signing_key),
        sarvam_api_key=None,
        llm_provider="unconfigured",
        llm_api_key=None,
    )
    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings

    applicant_tok = jwt.encode(
        {"sub": "11111111-1111-4111-8111-111111111111", "app_metadata": {"role": "msme_applicant"}},
        signing_key,
        algorithm="HS256",
    )
    reviewer_tok = jwt.encode(
        {"sub": "22222222-2222-4222-8222-222222222222", "app_metadata": {"role": "reviewer"}},
        signing_key,
        algorithm="HS256",
    )
    return TestClient(app), applicant_tok, reviewer_tok


@pytest.mark.asyncio
async def test_clause_aware_pdf_parsing_preserves_thresholds_exceptions_and_tables() -> None:
    pdf_bytes = build_synthetic_regulatory_pdf_bytes()
    parsed = await parse_pdf_document(pdf_bytes)
    assert parsed.page_count == 2
    assert parsed.is_mostly_scanned is False
    assert parsed.unreadable_pages == []

    src = _make_source(checksum_seed=pdf_bytes)
    chunks = chunk_regulatory_document(pages=parsed.pages, source=src)
    by_ref = {c.clause_ref: c for c in chunks}
    assert "SYN-CL-02" in by_ref
    assert "Exception:" in by_ref["SYN-CL-02"].clause_text
    assert "INR 5,000,000.00" in by_ref["SYN-CL-02"].clause_text
    assert by_ref["SYN-CL-02"].page_number == 1
    assert "SYN-CL-07" in by_ref
    assert "SYN-CL-04" in by_ref["SYN-CL-07"].cross_references
    assert by_ref["SYN-CL-07"].page_number == 2


@pytest.mark.asyncio
async def test_scanned_pdf_without_ocr_fails_honestly_without_fabricating_text() -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=200, height=200)
    # Render pure image-only PDF page with zero text stream
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 100, 100), False)
    pix.set_rect(pix.irect, (255, 255, 255))
    page.insert_image(pymupdf.Rect(10, 10, 110, 110), pixmap=pix)
    scanned_bytes = doc.tobytes()
    doc.close()

    parsed = await parse_pdf_document(scanned_bytes, ocr_backend=None)
    assert parsed.is_mostly_scanned is True
    assert parsed.unreadable_pages == [1]
    assert any("no OCR backend" in err for err in parsed.extraction_failures)


def test_embedding_dimension_validation_never_pads_or_truncates() -> None:
    valid = validate_embedding_vector(
        [0.0] * (EXPECTED_PGVECTOR_DIMENSION - 1) + [1.0],
        expected_dim=EXPECTED_PGVECTOR_DIMENSION,
    )
    assert len(valid) == EXPECTED_PGVECTOR_DIMENSION

    with pytest.raises(DomainValidationError, match="Incompatible embedding vector dimension"):
        validate_embedding_vector([1.0] * 768, expected_dim=EXPECTED_PGVECTOR_DIMENSION)

    with pytest.raises(DomainValidationError, match="zero-norm"):
        validate_embedding_vector([0.0] * EXPECTED_PGVECTOR_DIMENSION, expected_dim=1536)

    with pytest.raises(DomainValidationError, match="NaN"):
        bad = [1.0] + [0.0] * (EXPECTED_PGVECTOR_DIMENSION - 2) + [math.nan]
        validate_embedding_vector(bad, expected_dim=EXPECTED_PGVECTOR_DIMENSION)


def test_hybrid_retrieval_isolation_keyword_vs_vector_vs_hybrid_and_abstention() -> None:
    active_src = _make_source(checksum_seed=b"active")
    superseded_src = _make_source(
        version_label="0.9.0",
        status=SourceReviewStatus.SUPERSEDED,
        checksum_seed=b"sup",
    )
    future_src = _make_source(
        version_label="2.0.0",
        status=SourceReviewStatus.ACTIVE,
        effective_date=date.today() + timedelta(days=30),
        checksum_seed=b"future",
    )
    ext_research_src = _make_source(
        source_code="MARKET-NOTES",
        status=SourceReviewStatus.ACTIVE,
        env=SourceEnvironmentClass.OFFICIAL_PROD,
        permitted_use=PermittedUseClass.EXTERNAL_RESEARCH_NON_RUNTIME,
        is_synthetic=False,
        checksum_seed=b"research",
    )

    chunks = [
        SourceClauseChunk(
            source_id=active_src.source_id,
            source_code=active_src.source_code,
            source_version=active_src.version_label,
            clause_ref="SYN-CL-02",
            section_title="Turnover Threshold",
            page_number=1,
            clause_text="Units with annual turnover not exceeding INR 50 lakh use micro filing.",
            clause_hash=compute_sha256_hex(b"cl02"),
            embedding=_unit_vec(0),
        ),
        SourceClauseChunk(
            source_id=superseded_src.source_id,
            source_code=superseded_src.source_code,
            source_version=superseded_src.version_label,
            clause_ref="SYN-CL-OLD",
            section_title="Old Turnover",
            page_number=1,
            clause_text="Obsolete turnover threshold 10 lakh.",
            clause_hash=compute_sha256_hex(b"old"),
            embedding=_unit_vec(0),
        ),
        SourceClauseChunk(
            source_id=future_src.source_id,
            source_code=future_src.source_code,
            source_version=future_src.version_label,
            clause_ref="SYN-CL-FUTURE",
            section_title="Future Turnover",
            page_number=1,
            clause_text="Future effective threshold 90 lakh.",
            clause_hash=compute_sha256_hex(b"future"),
            embedding=_unit_vec(0),
        ),
        SourceClauseChunk(
            source_id=ext_research_src.source_id,
            source_code=ext_research_src.source_code,
            source_version=ext_research_src.version_label,
            clause_ref="EXT-1",
            section_title="Market Research",
            page_number=1,
            clause_text="Non-runtime research turnover commentary.",
            clause_hash=compute_sha256_hex(b"ext"),
            embedding=_unit_vec(0),
        ),
    ]
    sources = [active_src, superseded_src, future_src, ext_research_src]
    flt = RetrievalQueryFilter(
        journey_code="SYNTHETIC-MSME-REG-2026",
        environment_classification=SourceEnvironmentClass.SYNTHETIC_DEV,
    )

    # Kannada query translated safely while preserving numeric tokens ('50')
    res_hybrid = LocalHybridRetriever.retrieve(
        query="50 ಲಕ್ಷ ವಾರ್ಷಿಕ ವಹಿವಾಟು micro turnover",
        sources=sources,
        chunks=chunks,
        query_embedding=_unit_vec(0),
        flt=flt,
        mode=RetrievalMode.HYBRID,
    )
    assert not res_hybrid.abstained
    assert [r.chunk.clause_ref for r in res_hybrid.results] == ["SYN-CL-02"]
    assert res_hybrid.numeric_tokens_preserved is True
    assert res_hybrid.filtered_out_count == 3

    # Vector-only abstains on orthogonal query vector + no matching keyword override
    res_abstain = LocalHybridRetriever.retrieve(
        query="Completely unrelated maritime admiralty tariff",
        sources=sources,
        chunks=chunks,
        query_embedding=_unit_vec(100),
        flt=flt,
        mode=RetrievalMode.HYBRID,
    )
    assert res_abstain.abstained is True
    assert res_abstain.results == []


def test_citation_guard_blocks_hallucinations_mismatches_and_flags_source_conflicts() -> None:
    src = _make_source(checksum_seed=b"cg")
    ch1 = SourceClauseChunk(
        source_id=src.source_id,
        source_code=src.source_code,
        source_version=src.version_label,
        clause_ref="SYN-CL-02",
        section_title="Turnover Rule A",
        page_number=1,
        clause_text="Turnover threshold limit is INR 50 lakh for micro filing.",
        clause_hash=compute_sha256_hex(b"c1"),
    )
    ch2 = SourceClauseChunk(
        source_id=src.source_id,
        source_code=src.source_code,
        source_version=src.version_label,
        clause_ref="SYN-CL-02-CONFLICT",
        section_title="Turnover Rule B",
        page_number=2,
        clause_text="Turnover threshold amendment specifies INR 75 lakh for micro filing.",
        clause_hash=compute_sha256_hex(b"c2"),
    )
    ret = LocalHybridRetriever.retrieve(
        query="turnover threshold micro filing",
        sources=[src],
        chunks=[ch1],
        flt=RetrievalQueryFilter(
            journey_code="SYNTHETIC-MSME-REG-2026",
            environment_classification=SourceEnvironmentClass.SYNTHETIC_DEV,
            min_keyword_score=0.1,
        ),
        mode=RetrievalMode.KEYWORD_ONLY,
    )

    good = CitationClaim(
        claim_text="Micro filing threshold is INR 50 lakh.",
        classification=StatementClassification.EXACT_QUOTE,
        source_id=src.source_id,
        source_version=src.version_label,
        page_number=1,
        clause_ref="SYN-CL-02",
        supporting_span="Turnover threshold limit is INR 50 lakh",
    )
    invented = CitationClaim(
        claim_text="Fabricated tax exemption.",
        classification=StatementClassification.PLAIN_LANGUAGE_PARAPHRASE,
        source_id="00000000-0000-4000-8000-999999999999",
        source_version="1.0.0-synthetic",
        page_number=9,
        clause_ref="FAKE-CL-99",
        supporting_span="Exempt forever",
    )
    wrong_page = good.model_copy(update={"page_number": 4})

    res_ok = CitationGuard.validate(
        proposed_explanation="Per SYN-CL-02, threshold is INR 50 lakh.",
        proposed_citations=[good, invented, wrong_page],
        retrieved=ret.results,
        expected_env=SourceEnvironmentClass.SYNTHETIC_DEV,
    )
    assert len(res_ok.valid_citations) == 1
    assert len(res_ok.rejected_citations) == 2
    assert not res_ok.suppressed

    # Conflicting active clauses on same topic must not be resolved silently
    conflict_ret = LocalHybridRetriever.retrieve(
        query="turnover threshold micro filing",
        sources=[src],
        chunks=[ch1, ch2],
        flt=RetrievalQueryFilter(
            journey_code="SYNTHETIC-MSME-REG-2026",
            environment_classification=SourceEnvironmentClass.SYNTHETIC_DEV,
            min_keyword_score=0.1,
        ),
        mode=RetrievalMode.KEYWORD_ONLY,
    )
    res_conflict = CitationGuard.validate(
        proposed_explanation="Threshold is 50 lakh.",
        proposed_citations=[good],
        retrieved=conflict_ret.results,
        expected_env=SourceEnvironmentClass.SYNTHETIC_DEV,
    )
    assert res_conflict.source_conflict_detected is True
    assert res_conflict.suppressed is True
    assert len(res_conflict.source_conflicts) >= 1


def test_source_vault_permissions_duplicates_supersede_and_case_pack_invalidation() -> None:
    tc, app_tok, rev_tok = _stage_c_client()
    with tc:
        # 1. Applicant cannot register, review, activate, or supersede sources
        denied = tc.post(
            "/api/v1/sources/ingest",
            headers={"Authorization": f"Bearer {app_tok}"},
            data={
                "source_code": "SYN-UNAUTH",
                "title": "Blocked Source",
                "issuing_authority": "Tester",
                "version_label": "1.0.0",
                "raw_text": "SYN-CL-99: Blocked\nText",
            },
        )
        assert denied.status_code == 403

        # 2. Reviewer registers a draft PDF source -> duplicate hash is rejected
        pdf_bytes = build_synthetic_regulatory_pdf_bytes()
        created_case = tc.post(
            "/api/v1/synthetic/scenarios/SCN-01-NORMAL-PATHWAY/instantiate",
            headers={"Authorization": f"Bearer {app_tok}"},
            json={"apply_follow_up": False},
        )
        assert created_case.status_code == 201
        case_id = created_case.json()["case_id"]
        assert any(p["status"] == "current" for p in created_case.json()["packs"])

        # Seed existing default synthetic PDF first by listing sources, then ingest distinct doc
        src_list = tc.get("/api/v1/sources", headers={"Authorization": f"Bearer {rev_tok}"})
        assert src_list.status_code == 200
        active_id = src_list.json()[0]["source_id"]

        # Upload exact custom PDF twice -> second identical SHA-256 content hash rejected (422)
        first_up = tc.post(
            "/api/v1/sources/ingest",
            headers={"Authorization": f"Bearer {rev_tok}"},
            data={
                "source_code": "SYN-DUP-ORIG",
                "title": "Unique Fixture PDF A",
                "issuing_authority": "Board",
                "version_label": "1.0.0",
                "permitted_use": "synthetic_dev",
                "is_synthetic": "true",
            },
            files={"file": ("uniq_a.pdf", pdf_bytes, "application/pdf")},
        )
        assert first_up.status_code == 201

        dup_res = tc.post(
            "/api/v1/sources/ingest",
            headers={"Authorization": f"Bearer {rev_tok}"},
            data={
                "source_code": "SYN-DUP-COPY",
                "title": "Duplicate Hash Source",
                "issuing_authority": "Board",
                "version_label": "1.0.0",
                "permitted_use": "synthetic_dev",
                "is_synthetic": "true",
            },
            files={"file": ("dup.pdf", pdf_bytes, "application/pdf")},
        )
        assert dup_res.status_code == 422

        # 3. Reviewer registers new custom source -> must review before activate
        custom = tc.post(
            "/api/v1/sources/ingest",
            headers={"Authorization": f"Bearer {rev_tok}"},
            data={
                "source_code": "SYN-ADDENDUM",
                "title": "Synthetic Addendum Fixture",
                "issuing_authority": "Board",
                "version_label": "1.0.0-synthetic",
                "raw_text": "SYN-CL-10: Solar Exemption\nCondition: Units below 50 kW exempt.",
                "permitted_use": "synthetic_dev",
                "is_synthetic": "true",
            },
        )
        assert custom.status_code == 201
        custom_id = custom.json()["source"]["source_id"]
        assert custom.json()["source"]["review_status"] == "draft"

        early_act = tc.post(
            f"/api/v1/sources/{custom_id}/activate",
            headers={"Authorization": f"Bearer {rev_tok}"},
        )
        assert early_act.status_code == 422

        rev_ok = tc.post(
            f"/api/v1/sources/{custom_id}/review",
            headers={"Authorization": f"Bearer {rev_tok}"},
            json={"approve": True, "review_notes": "Reviewed"},
        )
        assert rev_ok.status_code == 200
        assert rev_ok.json()["review_status"] == "reviewed"

        act_ok = tc.post(
            f"/api/v1/sources/{custom_id}/activate",
            headers={"Authorization": f"Bearer {rev_tok}"},
        )
        assert act_ok.status_code == 200
        assert act_ok.json()["review_status"] == "active"

        # 4. Superseding active base source flags impacted rules & invalidates case packs
        sup_res = tc.post(
            f"/api/v1/sources/{active_id}/supersede",
            headers={"Authorization": f"Bearer {rev_tok}"},
            data={
                "new_version_label": "2.0.0-synthetic",
                "new_raw_text": (
                    "SYN-CL-02: Amended Turnover Threshold\n"
                    "Condition: Threshold updated to INR 4,500,000.00."
                ),
                "activate_new_source": "true",
            },
        )
        assert sup_res.status_code == 200
        sup_body = sup_res.json()
        assert sup_body["superseded_source"]["review_status"] == "superseded"
        assert sup_body["impact_report"]["rules_marked_for_review"] is True
        assert "RULE-SYN-PATH-MICRO" in sup_body["impact_report"]["impacted_rule_ids"]

        refreshed_case = tc.get(
            f"/api/v1/cases/{case_id}",
            headers={"Authorization": f"Bearer {app_tok}"},
        )
        assert all(p["status"] == "invalidated" for p in refreshed_case.json()["packs"])


def test_cross_environment_synthetic_isolation_enforced_in_official_mode() -> None:
    tc, _, rev_tok = _stage_c_client(organizer_confirmed=True)
    with tc:
        res = tc.post(
            "/api/v1/sources/ingest",
            headers={"Authorization": f"Bearer {rev_tok}"},
            data={
                "source_code": "OFFICIAL-TEST",
                "title": "Bad Mix",
                "issuing_authority": "Authority",
                "version_label": "1.0",
                "raw_text": "SYN-CL-01: Forbidden synthetic mix",
                "permitted_use": "synthetic_dev",
                "is_synthetic": "false",
            },
        )
        # Official doc cannot be labeled permitted_use=synthetic_dev (raises 403)
        assert res.status_code == 403


def test_canonical_draft_registration_is_provider_free_and_governed() -> None:
    from app.modules.knowledge_engine.manifest_citations import MANIFEST_SOURCE_CODE
    from app.modules.synthetic_journey import SYNTHETIC_SOURCE_CLAUSES

    tc, app_tok, rev_tok = _stage_c_client()
    endpoint = "/api/v1/sources/canonical-manifest/draft"
    headers = {"Authorization": f"Bearer {rev_tok}"}
    with tc:
        legacy = tc.get("/api/v1/sources", headers=headers).json()
        assert len(legacy) == 1
        assert tc.post(endpoint, headers={"Authorization": f"Bearer {app_tok}"}).status_code == 403
        result = tc.post(endpoint, headers=headers)
        assert result.status_code == 200, result.text
        data = result.json()
        source = data["source"]
        assert source["source_code"] == MANIFEST_SOURCE_CODE
        assert source["review_status"] == "draft"
        assert data["embedded_chunk_count"] == 0
        assert {c["clause_ref"] for c in data["clauses"]} == set(SYNTHETIC_SOURCE_CLAUSES)

        sid = source["source_id"]
        repeat = tc.post(endpoint, headers=headers)
        assert repeat.status_code == 200
        assert repeat.json()["source"]["source_id"] == sid
        assert tc.post(f"/api/v1/sources/{sid}/activate", headers=headers).status_code == 422

        approved = tc.post(
            f"/api/v1/sources/{sid}/review", headers=headers, json={"approve": True}
        )
        assert approved.status_code == 200
        activated = tc.post(f"/api/v1/sources/{sid}/activate", headers=headers)
        assert activated.status_code == 200
        assert activated.json()["review_status"] == "active"
        repeat = tc.post(endpoint, headers=headers)
        assert repeat.json()["source"]["source_id"] == sid
        assert repeat.json()["source"]["review_status"] == "active"
        sources = tc.get("/api/v1/sources", headers=headers).json()
        assert {s["source_id"] for s in sources} == {legacy[0]["source_id"], sid}
        assert next(s for s in sources if s["source_id"] == legacy[0]["source_id"]) == legacy[0]


@pytest.mark.parametrize("bad_field", ["raw_text", "version_label"])
def test_generic_ingestion_cannot_spoof_canonical_source(bad_field: str) -> None:
    from app.modules.knowledge_engine.manifest_citations import (
        MANIFEST_SOURCE_CODE,
        MANIFEST_SOURCE_VERSION,
        manifest_source_text,
    )

    tc, _, rev_tok = _stage_c_client()
    headers = {"Authorization": f"Bearer {rev_tok}"}
    data = {
        "source_code": MANIFEST_SOURCE_CODE,
        "title": "Synthetic fixture",
        "issuing_authority": "Synthetic board",
        "version_label": MANIFEST_SOURCE_VERSION,
        "raw_text": manifest_source_text(),
    }
    data[bad_field] = "incorrect"
    with tc:
        result = tc.post("/api/v1/sources/ingest", headers=headers, data=data)
        assert result.status_code == 422
        assert not any(
            s["source_code"] == MANIFEST_SOURCE_CODE
            for s in tc.get("/api/v1/sources", headers=headers).json()
        )


def test_canonical_registration_forbidden_in_official_mode() -> None:
    tc, _, rev_tok = _stage_c_client(organizer_confirmed=True)
    with tc:
        response = tc.post(
            "/api/v1/sources/canonical-manifest/draft",
            headers={"Authorization": f"Bearer {rev_tok}"},
        )
        assert response.status_code == 403


def test_canonical_review_and_activation_reject_corrupted_existing_chunks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.repositories.knowledge_repo import get_knowledge_repository

    tc, _, rev_tok = _stage_c_client()
    headers = {"Authorization": f"Bearer {rev_tok}"}
    endpoint = "/api/v1/sources/canonical-manifest/draft"
    with tc:
        created = tc.post(endpoint, headers=headers)
        assert created.status_code == 200
        sid = created.json()["source"]["source_id"]
        repo = get_knowledge_repository(tc.app.dependency_overrides[get_settings]())
        original = repo.list_clauses

        def incomplete(*args, **kwargs):
            chunks = original(*args, **kwargs)
            return [c for c in chunks if not (c.source_id == sid and c.clause_ref == "SYN-CL-03")]

        with monkeypatch.context() as ctx:
            ctx.setattr(repo, "list_clauses", incomplete)
            assert tc.post(endpoint, headers=headers).status_code == 422
            denied = tc.post(
                f"/api/v1/sources/{sid}/review", headers=headers, json={"approve": True}
            )
            assert denied.status_code == 422

        assert tc.post(
            f"/api/v1/sources/{sid}/review", headers=headers, json={"approve": True}
        ).status_code == 200
        monkeypatch.setattr(repo, "list_clauses", incomplete)
        assert tc.post(f"/api/v1/sources/{sid}/activate", headers=headers).status_code == 422
        sources = tc.get("/api/v1/sources", headers=headers).json()
        assert next(s for s in sources if s["source_id"] == sid)["review_status"] == "reviewed"
