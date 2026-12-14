# RegReady AI — SourceVault Governance & Rule-Staleness Specification

> **Status**: Implemented (Phase 4 Stage C)  
> **Governance Rule**: Until `ORGANIZER_JOURNEY_CONFIRMED = true`, only clearly watermarked `SYNTHETIC-MSME-REG-2026` fixtures may remain active at runtime.

---

## 1. Source Metadata & Lifecycle States

Each source in `SourceVaultManager` (`backend/app/modules/knowledge_engine/source_vault.py`) persists complete provenance:
- `source_id`, `source_code`, `title`, `issuing_authority`, `official_url`, `document_type`, `jurisdiction`
- `publication_date`, `effective_date`, `retrieval_date`, `version_label`, `checksum_sha256` (lowercase 64-hex SHA-256), `language`
- `permitted_use`: `runtime_decision` | `external_research_non_runtime` | `synthetic_dev`
- `environment_classification`: `synthetic_dev` | `official_prod` (`is_synthetic` parity strictly enforced)
- `review_status`: `draft` -> `reviewed` -> `active` -> `superseded` (or `rejected`)
- `superseded_source_id`, `created_by`, `reviewed_by`, `activated_by`, `activated_at`

---

## 2. Role & Isolation Guards

| Control | Enforcing Check | Tested Failure Status |
|---|---|---|
| Applicant upload / approval denial | `SourceVaultManager.require_reviewer_or_admin()` (`reviewer` or `admin` only) | HTTP `403` |
| Duplicate version / byte hash prevention | `SourceVaultManager.check_duplicate_source()` checking `(source_code, version_label)` and `checksum_sha256` | HTTP `422` (`duplicate_source_*`) |
| Draft activation gate | `SourceVaultManager.activate_source()` requires prior `reviewed` status | HTTP `422` (`invalid_source_activation_state`) |
| Synthetic-to-Official isolation | Blocks activating `is_synthetic=true` when `organizer_journey_confirmed=true`; blocks registering `is_synthetic=false` runtime sources when `organizer_journey_confirmed=false` | HTTP `403` (`environment_isolation`) |
| External research firewall | Blocks activating or retrieving any `permitted_use=external_research_non_runtime` document | Excluded & HTTP `403` |

---

## 3. Source Update & Deterministic Rule-Staleness Propagation

When a reviewer executes `POST /api/v1/sources/{source_id}/supersede`:
1. The prior source transitions to `review_status = 'superseded'` (excluded from all future RAG queries).
2. A new version is ingested, hashed, chunked, and embedded.
3. `SourceVaultManager.detect_source_update_impact()` diffs clause SHA-256 hashes between old and new chunks and maps affected `clause_reference` and `source_reference` values onto `RuleManifest.rules`.
4. Impacted rules trigger `knowledge_repo.flag_ruleset_source_change()` (`rulesets.source_change_review_required = true` in `0006`).
5. Active `StructuredDecisionPack` artifacts across affected cases are invalidated (`status = 'invalidated'`) with an append-only `AuditEventRecord` (`source_superseded_rules_review_required`).
6. No retrieved text is ever auto-compiled into executable deterministic rules.
