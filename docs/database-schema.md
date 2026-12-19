# RegReady AI — Database Schema Design (Supabase PostgreSQL + pgvector)

> **Migration Files**:  
> - [0001_initial_schema.sql](file:///d:/EY-Hackathon/supabase/migrations/0001_initial_schema.sql)  
> - [0002_rls_and_storage.sql](file:///d:/EY-Hackathon/supabase/migrations/0002_rls_and_storage.sql)  
> - [0003_phase2_hardening.sql](file:///d:/EY-Hackathon/supabase/migrations/0003_phase2_hardening.sql)  
> - [0004_phase25_persistence_and_least_privilege.sql](file:///d:/EY-Hackathon/supabase/migrations/0004_phase25_persistence_and_least_privilege.sql)  
> - [0005_evidence_graph_constraints_and_synthetic_ruleset.sql](file:///d:/EY-Hackathon/supabase/migrations/0005_evidence_graph_constraints_and_synthetic_ruleset.sql)  
> - [manual_storage_policies.sql](file:///d:/EY-Hackathon/supabase/manual_storage_policies.sql) *(deferred manual Dashboard SQL for `storage.objects`)*

## 1. Design Principles

1. **Immutable Fact History**: `business_facts` points to `current_version_id`, while `business_fact_versions` stores an append-only log of all extracted, edited, confirmed, document-supported, and superseded values.
2. **Separated Ledger Axes**: `regulatory_state_ledger` stores `applicability` separately from `fulfilment_status`, preventing conflation between "this rule applies" and "the MSME has supplied valid evidence".
3. **Strict Synthetic/Official Separation**: `regulatory_sources`, `rulesets`, and `business_cases` all carry an explicit `is_synthetic boolean NOT NULL` flag.
4. **Private Document Storage**: Uploaded files reside in a private Supabase Storage bucket (`msme-documents`) and generated packs in `readiness-artifacts`, referenced by path + SHA-256 checksum inside PostgreSQL.
5. **Row-Level Security (RLS)**:
   - `msme_applicant`: Read/write only their own `business_cases` and child records.
   - `reviewer`: Read cases escalated to review (`escalation_cases`) and read-only audit/facts for assigned or open escalations; cannot alter raw fact versions without audit trail.
   - `admin`: Manage `regulatory_sources`, `source_clauses`, `rulesets`, and view `evaluation_runs`.
   - `audit_logs`: Append-only for service/authenticated insert events; `UPDATE` and `DELETE` are denied to all non-superuser roles.

## 2. Entity-Relationship Overview

```mermaid
erDiagram
    user_profiles ||--o{ business_cases : owns
    business_cases ||--o{ conversation_turns : records
    business_cases ||--o{ business_facts : holds
    business_facts ||--o{ business_fact_versions : versions
    business_cases ||--o{ fact_contradictions : flags
    business_cases ||--o{ documents : attaches
    documents ||--o{ document_extractions : extracts
    regulatory_sources ||--o{ source_clauses : contains
    rulesets ||--o{ rule_executions : runs
    business_cases ||--o{ rule_executions : evaluates
    business_cases ||--o{ regulatory_state_ledger : tracks
    business_cases ||--o{ path_deltas : diffs
    business_cases ||--o{ evidence_edges : links
    business_cases ||--o{ escalation_cases : escalates
    business_cases ||--o{ readiness_packs : generates
    evaluation_runs ||--o{ evaluation_case_results : logs
    business_cases ||--o{ audit_logs : audits
```

## 3. Core Tables & Key Columns

| Table | Purpose | Key Constraints & Indexes |
|-------|---------|---------------------------|
| `user_profiles` | Maps `auth.users(id)` to application role (`msme_applicant`, `reviewer`, `admin`) and language preference | PK `id` -> `auth.users(id)` |
| `business_cases` | Represents a single fictional/permitted MSME regulatory journey session | `case_code` unique; `is_synthetic` boolean; owner FK |
| `conversation_turns` | Stores audio/text turn transcripts, user-edited transcripts, STT metadata, prompt-injection flag | `(case_id, sequence_no)` unique |
| `business_facts` | Current canonical pointer per `fact_key` in a case | `(case_id, fact_key)` unique; `is_decision_critical` |
| `business_fact_versions` | Versioned values (`jsonb`), provenance (`source_turn_id` / `source_document_id`), confirmation audit | `(fact_id, version_no)` unique |
| `fact_contradictions` | Tracks open/resolved conflicts between fact versions | Indexes on `(case_id, resolution_status)` |
| `regulatory_sources` | Official or synthetic source manifest entries with checksum & effective date | `source_code, version_label` unique; `is_synthetic` |
| `source_clauses` | Clause-aware chunks with SHA-256 hash, `tsvector` (`GIN` index), and `vector(1536)` (`HNSW` / `IVFFlat` ready) | `(source_id, clause_ref)` unique; GIN index on `search_tsv` |
| `rulesets` | Versioned deterministic rule manifests (`review_status`: `draft`/`reviewed`/`active`/`deprecated`) | `(ruleset_code, version_label)` unique |
| `rule_executions` | Immutable execution record capturing input snapshot and rule IDs | Index on `(case_id, executed_at DESC)` |
| `regulatory_state_ledger` | Current per-requirement applicability + fulfilment + citation `clause_id` references | `(case_id, requirement_code)` unique |
| `path_deltas` | Stores changes between consecutive rule executions and invalidated `readiness_packs` | Index on `(case_id, created_at DESC)` |
| `documents` | Uploaded document metadata (MIME, byte size, SHA-256, storage object key, intake status) | Size & MIME check constraints |
| `document_extractions` | Structured fields extracted from documents awaiting review/confirmation | FK `document_id` |
| `evidence_edges` | Graph edges linking facts, documents, clauses, rule executions, and ledger items | Indexes on `(case_id, from_node_id)` and `(case_id, to_node_id)` |
| `escalation_cases` | Human escalation queue items (`trigger_reason`, `unresolved_items_json`, reviewer decision) | Index on `(status, created_at)` |
| `readiness_packs` | Versioned readiness reports, watermarked mock apps, and escalation dossiers with invalidation tracking | `(case_id, pack_type, version_no)` unique; `watermark_text` NOT NULL |
| `evaluation_runs` | Metadata for real evaluation harness runs | Index on `started_at DESC` |
| `evaluation_case_results` | Per-scenario pass/fail, latency, token usage, cost, and failure reason | FK `run_id` |
| `audit_logs` | Tamper-resistant append-only audit trail for material decisions, rule edits, and auth events | Triggers/RLS block `UPDATE` and `DELETE` |

## 4. Phase 2 Hardening & Embedding Dimension Notes

- `0003_phase2_hardening.sql` extends `requirement_fulfilment` with `missing`, `unmet`, `conflicting`, `not_assessed`, and `not_required`; adds `business_cases.case_revision` (optimistic concurrency) and partial unique `idempotency_key` indexes on `business_fact_versions` and `rule_executions`; enforces `chk_rulesets_synthetic_env_match`; installs `prevent_fact_version_mutation()` trigger blocking `UPDATE`/`DELETE` on `business_fact_versions`; sets explicit `SET search_path = public` on triggers; and revokes `PUBLIC` execute grants on `SECURITY DEFINER` helpers (`current_user_role`, `owns_case`, `can_review_case`).
- `source_clauses.embedding` is typed as `vector(1536)` in `0001_initial_schema.sql` as a placeholder dimension prior to Phase 4 embedding model selection.

## 5. Phase 2.5 Live PostgreSQL Persistence & Least-Privilege Access (Stage A)

- `0004_phase25_persistence_and_least_privilege.sql` and `0005_evidence_graph_constraints_and_synthetic_ruleset.sql` complete remote Stage A schema alignment (`24` total tables in `public`, all `24` with `rowsecurity = true`):
  - Adds `case_evidence_submissions`, `case_candidate_facts`, `voice_processing_metrics`, and restricted `schema_migrations` tracking table.
  - Extends `fact_verification_status`, `evidence_edges` constraints, `conversation_turns.external_turn_id`, and seeds `RULESET-SYN-2026`.
  - Creates dedicated `NOBYPASSRLS` application runtime role `regready_app_runtime` (zero superuser/createdb/createrole/schema-CREATE/role-membership privileges), revokes write grants on workflow/decision tables from Supabase `authenticated` (`SELECT`-only Data API except self `user_profiles`), scopes `can_review_case` strictly to `ec.assigned_reviewer_id = auth.uid()` for `reviewer`, and revokes all runtime/API grants on `schema_migrations`.
- Routine backend persistence executes through `PostgresCaseRepository` (`backend/app/repositories/postgres_repo.py`) using `APP_DATABASE_URL` (`regready_app_runtime` over TLS + pooled `DISCARD ALL` cleanup + `is_local=true` request JWT claims) and never silently falls back to memory.
- **Storage Architecture Decision (Stage A Closure)**: Private buckets `msme-documents` and `readiness-artifacts` enforce `public = false` and default-deny `storage.objects` RLS (`manual_storage_policies.sql` intentionally **not** applied). All uploads, listings, short-lived `5–60s` signed URLs, DB metadata persistence (`public.documents`), compensating delete-on-rollback, and proxy downloads execute through authorized FastAPI routes using server-only credentials.
- **Stage C Schema (`0006_phase4_knowledge_and_docintel.sql`, APPLIED & VERIFIED)**:
  - SHA-256: `208ab095af6e86edf9409623dbf027b4509acb530c6188932009a45f99a7ce9d` (`37,960` bytes, `869` lines; applied to `regready-ai` over TLS `5432`, raising live `public` table count from `24` to `25` with all `25` tables `rowsecurity = true` and `63` public RLS policies, matching CI run `49722253644`).
  - **SourceVault Governance & Scoped Read Isolation**: Extends `regulatory_sources` with provenance/lifecycle columns (`reviewed_by`, `review_notes`, `activated_by`, `activated_at`, `superseded_source_id`), enforces `chk_regulatory_sources_synthetic_isolation`, `chk_regulatory_sources_superseded_not_self`, `chk_regulatory_sources_active_provenance`, replaces `0002` `FOR ALL` & `auth.uid() IS NOT NULL` policies with operation-specific `INSERT`/`UPDATE` policies (`regready_app_runtime`) and narrowed `SELECT` policies (`active` `synthetic_dev` non-research or exact relational historical citations via `public.has_historical_source_access(uuid)` backed by append-only `public.readiness_pack_source_citations` with `uq_readiness_packs_id_case` and UUID-matched `evidence_edges`/`regulatory_state_ledger`), and installs `enforce_regulatory_source_governance()` (`SET search_path = public, auth`, enforcing authenticated `reviewed_by` / `activated_by`) + `preserve_source_clauses_immutability()` triggers.
  - **Embedding Provenance & Hybrid Search**: Preserves `vector(1536)` with `hnsw (embedding vector_cosine_ops)`, adds generated `search_tsv_simple` GIN index, and enforces explicit `IS NOT NULL` provenance via `chk_source_clauses_embedding_provenance` (`embedding_dimension = 1536`, non-empty `embedding_model` & `embedding_version`, 64-hex `content_hash`).
  - **DocIntel Columns, Composite Document Integrity & Extraction Provenance**: Adds `page_count`, `image_width`, `image_height`, `is_scanned` to `public.documents` and DocIntel extraction/provenance columns (`extracted_text`, `ocr_backend_used`, `quality_warnings_json`, `discrepancies_json`, `prompt_injection_flagged`, `source_facts_json`, `page_numbers_json`, `bounding_boxes_json`, `confidence_notes`) to `public.document_extractions`; adds `uq_documents_id_case UNIQUE (id, case_id)`, enforces composite FKs `(document_id, case_id)` on `document_extractions`, `(storage_document_id, case_id)` on `case_evidence_submissions` (`ON DELETE SET NULL (storage_document_id)`), and `(source_document_id, case_id)` on `business_fact_versions`, plus immutability triggers (`prevent_document_identity_mutation`, `prevent_evidence_submission_reassignment`, `preserve_document_extraction_provenance`).
  - **Least-Privilege Ruleset Impact, Atomic Pack Invalidation & Telemetry**: Restricts `rulesets` `INSERT` and `UPDATE` RLS strictly to `'admin'`, upgrades `public.flag_ruleset_source_impact(uuid)` (`SECURITY DEFINER SET search_path = public, auth`, executable only by `regready_app_runtime`/`service_role`) to atomically flag matching rulesets, invalidate affected `current`/`draft` `readiness_packs`, and insert `audit_logs` in a single transaction, and upgrades `voice_processing_metrics` latency columns to `double precision`.
  - **Live Verification**: `db_migrate.py --dry-run` confirms `0001`–`0006` all `already_applied` in `public.schema_migrations`.

---

## 6. Phase 5 Migration (`0007_phase5_langgraph_checkpoints_and_pdf_artifacts.sql`, Applied Remotely)

- **SHA-256**: `18838fe6da8c4dbcdde7dc2323e002cb96ddd14d0df3605e8298df65cd60c120` (`10,397` bytes; applied cleanly to `regready-ai` after PG17 CI `#28`).
- **Staged Additions**:
  - `public.workflow_checkpoints`: Persists compiled LangGraph `StateGraph` (`regready_lg_v1`) serialized payloads (`checkpoint_json`, `metadata_json`, `writes_json`), `thread_id`, `checkpoint_id`, `workflow_status`, `case_revision`, and `ruleset_version` cleanly with zero raw audio, JWTs, or API secrets. Enforces `chk_workflow_checkpoints_thread_matches_case CHECK (thread_id = case_id::text)`, `enforce_workflow_checkpoint_integrity()` `BEFORE INSERT OR UPDATE` trigger (requiring `owner_user_id` parity with `business_cases` and blocking identity reassignment), `ENABLE ROW LEVEL SECURITY` (`workflow_checkpoints_select` for case owner/assigned reviewer; `regready_app_runtime` `INSERT`/`UPDATE` owner policies), and `trg_workflow_checkpoints_updated_at`.
  - `public.readiness_packs`: Extends pack rows with `artifact_storage_bucket`, `artifact_storage_path`, `artifact_filename`, `artifact_mime_type`, `artifact_sha256`, `artifact_size_bytes`, `artifact_generated_at`, `artifact_case_revision`, and `artifact_language`, constrained by `chk_readiness_packs_artifact_bucket` (`readiness-artifacts`), `chk_readiness_packs_artifact_mime` (`application/pdf`), `chk_readiness_packs_artifact_sha256`, `chk_readiness_packs_artifact_size`, and strict all-NULL-or-all-complete `chk_readiness_packs_artifact_completeness`.
  - `protect_readiness_pack_artifact_invalidation()` trigger (`BEFORE UPDATE`): prevents restoring an `invalidated` pack to `current`, blocks attaching new artifacts to already-invalidated packs, and blocks overwriting ANY pack/artifact identity field (`case_id`, `pack_type`, `version_no`, `case_revision`, `artifact_storage_bucket`, `artifact_storage_path`, `artifact_filename`, `artifact_mime_type`, `artifact_sha256`, `artifact_size_bytes`, `artifact_generated_at`, `artifact_case_revision`, `artifact_language`) once stored.

---

## 7. Corrective Compatibility Migration (`0008_scoped_auth_uid_helper_for_triggers.sql`, Applied Remotely)

- **SHA-256**: `e94f29874b5c3bab96b3c190cf64272568e62183d7883db401156f76700edd61` (`9,168` bytes; preserves `0001`–`0007` unmodified).
- **Scoped Least-Privilege Helper (`public.current_auth_uid()`)**:
  - `LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, auth` returning only `auth.uid()` without dynamic SQL or `auth.users` queries.
  - Revokes `EXECUTE` from `PUBLIC`, `anon`, and `authenticated`, granting `EXECUTE` strictly to `regready_app_runtime` and `service_role`; `regready_app_runtime` retains `has_schema_privilege(..., 'auth', 'USAGE') = false`.
- **Updated Triggers**: Replaces direct `auth.uid()` calls with `public.current_auth_uid()` in `public.enforce_regulatory_source_governance()` and `public.preserve_document_extraction_provenance()` while preserving all lifecycle, provenance, and immutability checks.

### Phase 6 Migration: `0009_phase6_authority_bridge_decisions.sql` (Applied & Verified Remotely)
- **SHA-256**: `07063488f02cb8c64a7fada14fa607be97498a168cfb94bfe7f61df41684a53f` (`19,799` bytes; applied cleanly to `regready-ai` over TLS `5432` after CI Run `#38`, raising live `public` table count to `27` with `all_rls_enabled = true`).
- **Escalation Lifecycle Columns**: Adds `case_revision`, `ruleset_version`, `requested_questions_json`, `clarification_response`, `dossier_json`, `resolved_by`, `resolved_at`, `last_action_by`, `last_action_at`, `UNIQUE (id, case_id)` (`uq_escalation_cases_id_case`), and partial unique index `uq_escalation_cases_active_trigger` on `(case_id, trigger_reason) WHERE status IN ('open', 'in_review', 'returned_to_user')`.
- **Append-Only Decisions & Provenance (`public.escalation_decisions`)**: Composite FK `(escalation_id, case_id) REFERENCES public.escalation_cases (id, case_id)`, `prevent_escalation_decision_mutation()` blocking UPDATE/DELETE, `enforce_escalation_decision_provenance()` binding `actor_role = public.current_user_role()`, `actor_user_id = public.current_auth_uid()`, and per-escalation `assigned_reviewer_id` ownership, strict RLS (`escalation_decisions_insert` / `owns_case` / `can_review_case`), and `SELECT, INSERT`-only runtime grant to `regready_app_runtime`.
- **Bounded Reviewer Re-Evaluation & Reopen**: `enforce_escalation_governance()` (using `public.current_auth_uid()`, validating initial assignee roles and `last_action_by`, blocking applicant edits to reviewer fields, and permitting admin `resolved -> in_review` reopen only when active `resolved_by`/`resolved_at` are cleared), `escalation_cases_owner_respond_update`, `protect_business_case_reviewer_reeval()`, and `can_review_case()` policies for deterministic re-evaluation outputs without granting reviewers write access to applicant facts/documents/transcripts.
