# RegReady AI — Regulatory Source Manifest (Phase 0 Baseline)

> **CRITICAL NOTICE**: As of Phase 0 initialization (`2026-12-13`), the **EY Techathon 7.0 organizer-prescribed regulatory journey has NOT yet been confirmed in this workspace**.  
> Therefore, **ZERO real regulatory thresholds, statutory eligibility rules, official government URLs, or compliance checklists are claimed or hardcoded here**.  
> Until the organizer-prescribed journey is confirmed and verified official primary sources are ingested in Phase 4, all fixtures used for development and testing MUST carry `is_synthetic = true` and `source_code` prefixed with `SYNTHETIC-`.

---

## 1. Source Governance Policy

1. **No Invention Rule**: Every requirement, clause, threshold, and document item surfaced by the application must trace back to an entry in `regulatory_sources` and a specific `source_clauses.clause_ref`.
2. **Primary Sources Only (When Confirmed)**: Once the organizer specifies the target MSME regulatory journey (e.g., a specific registration, license, subsidy, or permit workflow), only primary Indian central/state government gazettes, official ministry/department notifications, and official scheme guidelines will be registered in `regulatory_sources`.
3. **Immutable Hashing & Versioning**: Every ingested source document stores `checksum_sha256`, `effective_date`, `version_label`, and `ingested_by`. Updating an official document creates a new `version_label` rather than overwriting active historical citations.
4. **Citation Validation**: Responses from the explanation layer are validated against `source_clauses`; any ungrounded citation ID is stripped and logged as a validation error.

---

## 2. Current Source Manifest Table

| Source Code | Title | Authority | Status | `is_synthetic` | Planned Use |
|-------------|-------|-----------|--------|----------------|-------------|
| `PENDING-ORG-JOURNEY` | Organizer-Prescribed MSME Regulatory Journey Specification | EY Techathon 7.0 Organizers / Designated Official Indian Authority | **Awaiting Confirmation** | `false` (target) | Replaces synthetic fixtures before official activation & Phase 8 demo |
| `SYNTHETIC-MSME-REG-2026` | Synthetic Prototype MSME Registration & Inspection Fixture (Development Only) | RegReady Synthetic Fixture Board (NOT GOVT) | **Active in Phase 2–4 Dev/Test (`1.0.0-synthetic`, PDF chunked + 1536-d indexed)** | `true` | Deterministic rules (`SYN-CL-01`..`SYN-CL-07`), Hybrid RAG & CitationGuard testing; blocked in `production`/`organizer_journey_confirmed=true` |
| `SYNTHETIC-DOC-RULES-2026` | Synthetic Supporting Document Validation Fixture (Development Only) | RegReady Synthetic Fixture Board (NOT GOVT) | **Active in Phase 4 DocIntel Dev Fixtures** | `true` | DocIntel PDF/JPEG/PNG extraction, missing-field, category, and speech-vs-doc contradiction verification |

---

## 3. Synthetic MSME Profile Governance

- No real Indian MSMEs, PANs, Aadhaar numbers, GSTINs, bank details, or personal phone numbers may ever be placed in fixtures, tests, or screenshots.
- All development test cases must use clearly fictitious entities (e.g., `"Synthetic Demo Looms Pvt Ltd (Fictional Fixture)"`, synthetic placeholder IDs like `"SYNTH-CASE-001"`).
- Any uploaded sample PDFs/images used during Phase 4–8 testing must be synthetic mock documents created specifically for testing.
