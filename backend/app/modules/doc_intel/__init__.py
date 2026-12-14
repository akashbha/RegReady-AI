"""DocIntel package: supporting document extraction, quality checks & conflict detection."""

from app.modules.doc_intel.extractor import (
    DocumentExtractionRecord,
    DocumentQualityInspection,
    ExtractedDocumentField,
    SpeechDocumentDiscrepancy,
    build_discrepancy_voice_summary,
    build_synthetic_pdf_document_bytes,
    detect_speech_vs_document_discrepancies,
    extract_document_intelligence,
    inspect_image_quality,
)

__all__ = [
    "DocumentExtractionRecord",
    "DocumentQualityInspection",
    "ExtractedDocumentField",
    "SpeechDocumentDiscrepancy",
    "build_discrepancy_voice_summary",
    "build_synthetic_pdf_document_bytes",
    "detect_speech_vs_document_discrepancies",
    "extract_document_intelligence",
    "inspect_image_quality",
]
