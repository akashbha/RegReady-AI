# RegReady AI — DocIntel & Document-to-Voice Contradiction Specification

> **Status**: Implemented (Phase 4 Stage C)  
> **Primary Privacy Boundary**: Uploaded files (`application/pdf`, `image/jpeg`, `image/png` up to 10 MB / 50 pages) enter private storage strictly through authorized FastAPI routes (`POST /api/v1/cases/{case_id}/files/upload`) after magic-byte, filename traversal, and optimistic case revision validation.

---

## 1. Document Extraction & Quality Inspection (`doc_intel/extractor.py`)

Calling `POST /api/v1/cases/{case_id}/files/{document_id}/extract` triggers `extract_document_intelligence()`:

1. **Format & Readability Checks**
   - **PDFs**: Parsed with PyMuPDF (`parse_pdf_document()`), capturing page count, scanned-page indicators, table Markdown, unreadable page numbers, and word bounding-box rectangles (`word_boxes_by_page`).
   - **JPEG / PNG Images**: Inspected via Pillow + NumPy (`inspect_image_quality()`), computing pixel width/height, finite-difference Laplacian blur variance (`blur_laplacian_score`, warning `blurred_or_out_of_focus_image` when `< 35.0`), and pixel luminance std-dev (`contrast_std`, warning `very_low_contrast_or_blank_scan` when `< 18.0`), then dispatched to `GeminiVisionOCRBackend` (or `TesseractOCRBackend` if installed).
2. **Untrusted Content & Category Guards**
   - Screens extracted text via `screen_prompt_injection()`, raising `prompt_injection_flagged = true` and skipping LLM extraction on injected text while preserving explicit warnings.
   - Verifies category keywords (`_DOC_TYPE_CATEGORY_KEYWORDS`) -> emits `possible_incorrect_document_category` on mismatches (e.g., catering invoice uploaded as `synthetic_audit_attestation`).
   - Checks required fields (`REQUIRED_FIELDS_BY_DOC_TYPE`) -> lists missing items in `missing_required_fields`.
3. **Strict Provenance & Normalization**
   - Every candidate `ExtractedDocumentField` links verbatim `raw_text`, exact normalized value (`Decimal`/paise via `normalize_fact_value` and `parse_indian_quantity`, enum alias normalization such as `leased -> leased_industrial`), `document_id`, `page_number`, and PDF `bounding_box` coordinates.
   - Explicit notice carried on every record: *"requires user confirmation and does not constitute government authentication."*

---

## 2. Speech-to-Document Contradiction Workflow

- **Uploading Does Not Auto-Satisfy Obligations**: `/files/{doc_id}/extract` stores a reviewable `DocumentExtractionRecord` on the case (`intake_status = extracted_pending_review | conflict_detected | extraction_failed`) and never updates `business_facts` or `evidence_items` autonomously.
- **Discrepancy Detection**: `detect_speech_vs_document_discrepancies()` compares each extracted normalized value against currently confirmed `BusinessFactRecord` values (`Decimal`-exact for currency). Mismatches produce structured `SpeechDocumentDiscrepancy` records and localized EN/HI/KN spoken alert summaries via `build_discrepancy_voice_summary()`.
- **Explicit Resolution (`POST /api/v1/cases/{case_id}/extractions/{extraction_id}/resolve`)**:
  - `flag_conflict`: Creates an `EvidenceSubmissionRecord` (`status="conflicting"`) plus open `FactContradiction` -> `PathDeltaEngine` + `ReadinessDecisionEngine` transition case readiness to `conflicting_evidence`, blocking `ready_for_mock_preparation`.
  - `accept_document_facts`: With `override_conflicting_fields = true`, records an immutable `EVIDENCE_SUPPORTED` `BusinessFactVersion` referencing `doc:<document_id>`, resolves open contradictions cleanly (`has_open_contradictions() == False`), recomputes full `PathDeltaEngine` DAG (fixing stale incremental omission risk), invalidates outdated readiness packs, and generates optional Sarvam Bulbul v4 Flash spoken explanation without rolling back the persisted mutation if TTS fails.
  - `reject_extraction`: Marks document rejected while preserving existing confirmed business facts.
