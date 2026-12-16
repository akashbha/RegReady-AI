# RegReady AI — Phase 5 Readiness Report & Watermarked PDF Artifact Specification

> **Watermark (Every Page)**: `SYNTHETIC PROTOTYPE - NOT FOR OFFICIAL SUBMISSION`  
> **Private Bucket**: `readiness-artifacts` (`public = false`, default-deny `storage.objects` RLS, FastAPI-controlled access only)

---

## 1. Extended `StructuredDecisionPack` Contract

Implemented in [readiness_pack/__init__.py](file:///d:/EY-Hackathon/backend/app/modules/readiness_pack/__init__.py):

- **Three Pack Variants**:
  1. `readiness_report` (`ReadinessOutcome` in `needs_clarification`, `missing_information`, `missing_documents`, `prescribed_requirement_unmet`, `conflicting_evidence`)
  2. `mock_application` (`ready_for_mock_preparation` AND `is_complete_mock_package = true`)
  3. `escalation_dossier` (`human_clarification_required`)
- **Explicit Fields**:
  - `business_name`, `journey_id`, `journey_version`, `ruleset_id`, `ruleset_version`, `pack_version_label`, `is_complete_mock_package`
  - Confirmed facts (`value`, `units`/`currency`, `verification_status`, `version_no`, `source_evidence_ref`)
  - Two-axis Regulatory State Ledger split cleanly into Applicable/Conditional/Unresolved vs Inapplicable requirements
  - `missing_information`, `missing_evidence`, `unmet_requirements`, `conflicting_items`, `conditional_or_unmet_reasons`
  - `document_contradiction_summary` (DocIntel discrepancies), `escalation_reasons`, `delta_summary` (PathDelta diff), `permissible_next_actions`
  - `source_references`, structured `cited_sources` (`readiness_pack_source_citations`), `audit_references`, `created_at`
  - `artifact: ReadinessPdfArtifactMeta | null` (`storage_bucket`, `storage_object_path`, `filename`, `mime_type`, `sha256_hash`, `size_bytes`, `generated_at`, `case_revision`, `language_code`)

---

## 2. Pure Native PyMuPDF Rendering & Security

Implemented in [pdf_renderer.py](file:///d:/EY-Hackathon/backend/app/modules/readiness_pack/pdf_renderer.py):

- Uses PyMuPDF vector/text drawing primitives directly (`insert_text`, `insert_textbox`, `draw_rect`, `draw_line`) — **zero HTML parsing, zero WeasyPrint/browser rendering, zero external URL fetches**, eliminating HTML-to-PDF SSRF and XSS/local-file-read vectors.
- Produces **text-selectable multi-page PDFs** using Standard PDF Helvetica (`helv`/`hebo`) for deterministic ASCII legibility + optional subsetted Unicode system fonts (`Nirmala.ttc`/`NotoSans`/`DejaVuSans`) for localized Hindi (`hi-IN`) and Kannada (`kn-IN`) section headers.
- Every page stamps the header, diagonal synthetic watermark layer, boxed top warning banner, and `Page N of M` footer containing `SYNTHETIC PROTOTYPE - NOT FOR OFFICIAL SUBMISSION` and `CURRENT` or red `HISTORICAL / INVALIDATED`.
- Prohibited compliance/approval phrasing assertions (`assert_no_prohibited_claims`) run before PDF byte generation.

---

## 3. Private Storage, Integrity & Invalidation Guarantees

- **Path Isolation**: Server-controlled object key `{owner_uuid}/{case_uuid}/{pack_uuid}/{sanitized_filename}.pdf` uploaded via `x-upsert=false` (`PrivateDocumentStorage`), with compensating `delete_object()` if DB persistence fails.
- **Endpoints**:
  - `POST /api/v1/cases/{case_id}/readiness/{pack_id}/pdf`
  - `GET /api/v1/cases/{case_id}/readiness/{pack_id}/pdf/download` (verifies case ownership / assigned reviewer + path prefix + SHA-256 checksum on every download)
  - `POST /api/v1/cases/{case_id}/readiness/{pack_id}/pdf/download-url` (`5–60s` bounded signed URL)
- **Migration `0007` Protections**: `chk_readiness_packs_artifact_sha256`, `chk_readiness_packs_artifact_bucket`, `chk_readiness_packs_artifact_completeness`, and `protect_readiness_pack_artifact_invalidation()` trigger block restoring invalidated packs or overwriting an already-stored `artifact_sha256`.
