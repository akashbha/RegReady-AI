"""Knowledge Engine: SourceVault, PDF/OCR ingestion, embeddings, hybrid RAG, and CitationGuard."""

from __future__ import annotations

import pymupdf

from app.modules.knowledge_engine.citation_guard import (
    CitationClaim,
    CitationGuard,
    CitationGuardResult,
    RejectedCitationRecord,
    SourceConflictWarning,
    StatementClassification,
)
from app.modules.knowledge_engine.embeddings import (
    EXPECTED_PGVECTOR_DIMENSION,
    ConfigurableEmbeddingAdapter,
    EmbeddingBatchResult,
    EmbeddingProvider,
    validate_embedding_vector,
)
from app.modules.knowledge_engine.ingestion import (
    ParsedPdfPage,
    ParsedPdfResult,
    chunk_regulatory_document,
    parse_pdf_document,
)
from app.modules.knowledge_engine.ocr import (
    GeminiVisionOCRBackend,
    OCRBackend,
    OCRCapabilityReport,
    OCRPageResult,
    TesseractOCRBackend,
    evaluate_ocr_capabilities,
)
from app.modules.knowledge_engine.retrieval import (
    LocalHybridRetriever,
    RetrievalMode,
    RetrievalQueryFilter,
    RetrievalResponse,
    RetrievedClauseItem,
    build_pgvector_hybrid_sql,
    is_eligible_source,
    prepare_multilingual_query,
)
from app.modules.knowledge_engine.source_vault import (
    ClauseType,
    PermittedUseClass,
    RegulatorySourceRecord,
    SourceClauseChunk,
    SourceEnvironmentClass,
    SourceReviewStatus,
    SourceUpdateImpactReport,
    SourceVaultManager,
    compute_sha256_hex,
)
from app.modules.knowledge_engine.source_vault_contracts import (
    SourceManifestEntry,
    ValidatedCitation,
)

__all__ = [
    "CitationClaim",
    "CitationGuard",
    "CitationGuardResult",
    "ClauseType",
    "ConfigurableEmbeddingAdapter",
    "EXPECTED_PGVECTOR_DIMENSION",
    "EmbeddingBatchResult",
    "EmbeddingProvider",
    "GeminiVisionOCRBackend",
    "LocalHybridRetriever",
    "OCRBackend",
    "OCRCapabilityReport",
    "OCRPageResult",
    "ParsedPdfPage",
    "ParsedPdfResult",
    "PermittedUseClass",
    "RegulatorySourceRecord",
    "RejectedCitationRecord",
    "RetrievalMode",
    "RetrievalQueryFilter",
    "RetrievalResponse",
    "RetrievedClauseItem",
    "SourceClauseChunk",
    "SourceConflictWarning",
    "SourceEnvironmentClass",
    "SourceManifestEntry",
    "SourceReviewStatus",
    "SourceUpdateImpactReport",
    "SourceVaultManager",
    "StatementClassification",
    "TesseractOCRBackend",
    "ValidatedCitation",
    "build_pgvector_hybrid_sql",
    "build_synthetic_regulatory_pdf_bytes",
    "chunk_regulatory_document",
    "compute_sha256_hex",
    "evaluate_ocr_capabilities",
    "is_eligible_source",
    "parse_pdf_document",
    "prepare_multilingual_query",
    "validate_embedding_vector",
]


def build_synthetic_regulatory_pdf_bytes() -> bytes:
    """Build a valid multi-page synthetic fixture PDF for SYNTHETIC-MSME-REG-2026 ingestion."""
    doc = pymupdf.open()
    page1_lines = [
        "SYNTHETIC PROTOTYPE DEVELOPMENT FIXTURE - NOT AN OFFICIAL REGULATION",
        "Journey ID: SYNTHETIC-MSME-REG-2026 | Version: 1.0.0-synthetic | Jurisdiction: India",
        "",
        "SYN-CL-01: Enterprise Sector Definition and Classification",
        "Definition: Qualifying synthetic MSME units operate in manufacturing, service, or trading "
        "sectors. Service enterprises follow accelerated digital filing under Clause SYN-CL-06, "
        "whereas manufacturing units follow threshold screening under SYN-CL-02.",
        "",
        "SYN-CL-02: Annual Turnover Pathway Thresholds",
        "Condition: Non-service manufacturing or trading units with confirmed annual turnover "
        "not exceeding INR 5,000,000.00 (50 lakh rupees) enter PATHWAY_MICRO_EXEMPT_FILING. "
        "Units exceeding INR 5,000,000.00 (50 lakh rupees) require PATHWAY_STANDARD_REGISTRATION.",
        "Exception: Provided that if total workforce exceeds 20 employees under SYN-CL-03, "
        "standard registration rules apply regardless of turnover.",
        "",
        "SYN-CL-03: Workforce Headcount Threshold",
        "Manufacturing or trading establishments employing 20 or fewer employees qualify "
        "for simplified micro verification; above 20 employees uses standard verification.",
        "",
        "[1] Note: All monetary thresholds in SYNTHETIC-MSME-REG-2026 are fictional fixtures.",
    ]
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((45, 55), "\n".join(page1_lines), fontsize=10.5)

    page2_lines = [
        "SYNTHETIC PROTOTYPE DEVELOPMENT FIXTURE - PAGE 2",
        "",
        "SYN-CL-04: Prohibited Heritage Zone Restriction",
        "Condition: Establishments must not operate inside a notified prohibited heritage "
        "conservation zone (in_prohibited_heritage_zone = false). If an enterprise operates inside "
        "a prohibited zone, eligibility is barred and a regulatory blocker is recorded.",
        "",
        "SYN-CL-05: Hazardous Solvent Inspection Control",
        "Manufacturing or trading premises storing or using hazardous industrial solvents require "
        "mandatory safety attestation (synthetic_safety_plan). Domestic artisan units without "
        "hazardous solvents are exempt from the hazardous safety inspection addendum.",
        "",
        "SYN-CL-06: Premises Tenure and Leased NOC Mandate",
        "Condition: All non-service units require valid identity verification. Leased premises "
        "require landowner No Objection Certificate evidence (synthetic_lease_noc); owned or "
        "home-artisan units require premises declaration only.",
        "",
        "SYN-CL-07: Ambiguous Coastal Buffer Sub-Clause (Human Escalation Trigger)",
        "Cross-reference: See Clause SYN-CL-04. Where municipal sub-zone boundaries near mixed "
        "heritage corridors lack published boundary notifications, automated processing must "
        "abstain and escalate to AuthorityBridge human review.",
    ]
    p2 = doc.new_page(width=595, height=842)
    p2.insert_text((45, 55), "\n".join(page2_lines), fontsize=10.5)

    out = doc.tobytes()
    doc.close()
    return out
