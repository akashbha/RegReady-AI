"""Tests verifying the 10 module contracts, synthetic watermarks, and ledger design."""

from fastapi.testclient import TestClient

from app.modules.readiness_pack import (
    SYNTHETIC_WATERMARK_TEXT,
    PackType,
    ReadinessPackMetadata,
    contains_prohibited_certification_claim,
)
from app.modules.regulatory_ledger import (
    LedgerRequirementState,
    RequirementApplicability,
    RequirementFulfilment,
)


def test_ten_core_modules_registered(client: TestClient) -> None:
    response = client.get("/api/v1/modules")
    assert response.status_code == 200
    modules = response.json()
    assert len(modules) == 10
    names = [m["name"] for m in modules]
    assert names == [
        "VaaniEngine",
        "Business Context Manager",
        "Minimum Question Engine",
        "Knowledge Engine",
        "PathDelta Engine",
        "EvidenceGraph",
        "Regulatory State Ledger",
        "AuthorityBridge",
        "Readiness Pack",
        "Evaluation Harness",
    ]


def test_supported_languages_endpoint(client: TestClient) -> None:
    response = client.get("/api/v1/languages")
    assert response.status_code == 200
    langs = response.json()
    codes = {lang["code"] for lang in langs}
    assert {"en-IN", "hi-IN", "ta-IN", "te-IN", "bn-IN", "mr-IN"}.issubset(codes)


def test_system_manifest_exposes_synthetic_watermark_and_pending_journey(
    client: TestClient,
) -> None:
    response = client.get("/api/v1/system/manifest")
    assert response.status_code == 200
    manifest = response.json()
    assert manifest["watermark_text"] == SYNTHETIC_WATERMARK_TEXT
    assert len(manifest["workflow_nodes"]) == 7
    sources = {s["source_code"]: s for s in manifest["source_manifest"]}
    assert sources["PENDING-ORG-JOURNEY"]["ingestion_status"] == "awaiting_confirmation"
    assert sources["SYNTHETIC-MSME-REG-2026"]["is_synthetic"] is True


def test_readiness_pack_certification_guard() -> None:
    meta = ReadinessPackMetadata(pack_type=PackType.MOCK_APPLICATION, version_no=1)
    assert meta.watermark_text == SYNTHETIC_WATERMARK_TEXT
    assert contains_prohibited_certification_claim("This business is officially approved.") is True
    assert contains_prohibited_certification_claim("Compliance certified MSME unit") is True
    assert contains_prohibited_certification_claim(meta.disclaimer) is False


def test_ledger_separates_applicability_and_fulfilment() -> None:
    entry = LedgerRequirementState(
        requirement_code="REQ-SYN-01",
        title="Synthetic proof of premises",
        applicability=RequirementApplicability.APPLICABLE,
        fulfilment_status=RequirementFulfilment.MISSING_EVIDENCE,
        depends_on_facts=["premises_ownership_type"],
        citation_clause_refs=["SYN-CL-01"],
    )
    assert entry.applicability == RequirementApplicability.APPLICABLE
    assert entry.fulfilment_status == RequirementFulfilment.MISSING_EVIDENCE
