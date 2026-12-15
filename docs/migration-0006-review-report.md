# RegReady AI — Sanitized Connectivity & Migration `0006` Preflight Review Report

> **Review Date**: `2026-12-16`  
> **Target Environment**: `SYNTHETIC-MSME-REG-2026` (`ORGANIZER_JOURNEY_CONFIRMED = false`, Supabase project `regready-ai`, Mumbai `ap-south-1`, `PostgreSQL 17.12`)  
> **Execution Status**: **STOPPED AT APPROVAL GATE (`0006` NOT APPLIED REMOTELY)**
> **Verified Against Code Commit**: `2136f54148db133631a01f08965dafd8c919e34c` (CI Run `#13` / [`49722253644`](https://github.com/akashbha/RegReady-AI/actions/runs/49722253644))

---

## 1. Sanitized Connectivity & TLS Diagnostics

All probes executed read-only with zero credential or URI exposure, without disabling OS firewalls/antivirus, without hardcoding transient ELB IPs, and retaining session pooling on port `5432` (no transaction pooling on `6543`).

| Check | Target Host / Port | Observed Result | Classification |
|---|---|---|---|
| **DNS (Session Pooler)** | `aws-0-ap-south-1.pooler.supabase.com` | `CNAME` ELB -> `A`: `3.111.105.85`, `65.0.195.55`; previously also observed NAT64 `AAAA`: `64:ff9b::36f:6955` | **Healthy** |
| **TCP `5432` (Session Pooler)** | `aws-0-ap-south-1.pooler.supabase.com:5432` | `TcpTestSucceeded = True`, `RemotePort = 5432` | **Reachable** |
| **TCP `443` (HTTPS REST/Auth)** | `nugaungevgeieimbczds.supabase.co:443` | `TcpTestSucceeded = True`, `RemotePort = 443` | **Healthy** |
| **PostgreSQL TLS `verify-full` Probe** | `aws-0-ap-south-1.pooler.supabase.com:5432` vs CI `pg17-verify` container | Remote Supabase connects encrypted via `sslmode=require` (fails `verify-full` with public `certifi` absent `prod-ca-2021.crt`); **`sslmode=verify-full` passed** in CI PostgreSQL 17 (`SUPABASE_PG_SSLROOTCERT`) | **Remote `require`; CI `verify-full` Verified** |
| **Migration Preflight (`--dry-run`)** | `backend/scripts/db_migrate.py --dry-run` (`DATABASE_URL`, session pooler `5432`) | Connected cleanly to `PostgreSQL 17.12` (`ssl_in_use = True`, `effective_sslmode = require`); `existing_public_table_count = 24`; `0001`–`0005` `already_applied` matching exact SHA-256; `0006` (`208ab095...9d`) `pending` | **Ready for Final Approval** |
| **Disposable PostgreSQL 17 + `pgvector` Suite** | GitHub Actions `postgres-17-migration-verify` ([`49722253644`](https://github.com/akashbha/RegReady-AI/actions/runs/49722253644)) | Local Docker Engine unavailable on Windows host; isolated CI `pgvector/pgvector:pg17` TLS container ran **Fresh (`0001`–`0006`)** + **Upgrade (`0001`–`0005` -> `SYN-UPGRADE-PRE0006` seed -> `0006`)** + **`3/3` runtime tests (`3.99s`)** | **Verified in Isolated PG17 CI** |

### Safe TLS `verify-full` Configuration Steps
To upgrade `DATABASE_URL` and `APP_DATABASE_URL` from `sslmode=require` to `sslmode=verify-full`:
1. Download `prod-ca-2021.crt` from **Supabase Dashboard -> Project Settings -> Database -> SSL Configuration**.
2. Save it locally outside git (or set `SUPABASE_PG_SSLROOTCERT=D:\certs\prod-ca-2021.crt` in `backend/.env`, or place it at `%APPDATA%\postgresql\root.crt`). `backend/app/db/__init__.py` automatically upgrades both migration and runtime connections to `sslmode=verify-full` once `SUPABASE_PG_SSLROOTCERT` exists.

---

## 2. Migration `0006` Security Corrections & Compatibility Audit

- **File**: [0006_phase4_knowledge_and_docintel.sql](file:///d:/EY-Hackathon/supabase/migrations/0006_phase4_knowledge_and_docintel.sql) (`869` lines, `37,960` bytes)
- **Recalculated SHA-256 Digest**: `208ab095af6e86edf9409623dbf027b4509acb530c6188932009a45f99a7ce9d`
- **Previously Applied Migrations `0001`–`0005`**: Verified unmodified and checksum-matched in live `public.schema_migrations`:
  - `0001_initial_schema.sql`: `06b802d59d43fa73910145288ca0771d8c789c2858e6c25b3e2f1918c95eae75` (`21,497` bytes)
  - `0002_rls_and_storage.sql`: `037f8bd744c6e492291451587df0a774993b9f379434bf356722f57e0fec11f3` (`11,868` bytes)
  - `0003_phase2_hardening.sql`: `a8772d1d5c8a65ea85613ca96fb5c38b1a6827b020b4f6a8519ed49bc5d692ec` (`6,142` bytes)
  - `0004_phase25_persistence_and_least_privilege.sql`: `64c584635682218f3c1b602184833d4b3963e920c88c70ac5c28578085478d47` (`20,612` bytes)
  - `0005_evidence_graph_constraints_and_synthetic_ruleset.sql`: `9a9eabe6a5229fb0ebcfe458c07c4d81ca179b076f614a45171ea057637ce6c3` (`2,433` bytes)

### All 6 Post-Audit Security Corrections Applied Before Remote Execution
1. **Explicit `IS NOT NULL` Embedding Provenance CHECK**:
   - Strengthened `chk_source_clauses_embedding_provenance` so non-null embeddings strictly require `embedding_dimension IS NOT NULL AND embedding_dimension = 1536`, `embedding_model IS NOT NULL AND btrim(embedding_model) <> ''`, `embedding_version IS NOT NULL AND btrim(embedding_version) <> ''`, and `content_hash IS NOT NULL AND content_hash ~ '^[a-f0-9]{64}$'` (eliminating PostgreSQL `NULL` three-valued CHECK bypass).
   - Paired with `SourceVaultManager.validate_chunk_embedding_provenance()` and `PostgresKnowledgeRepository.save_source()` `ON CONFLICT` `COALESCE` updates preserving `embedding_version` and `content_hash`.
2. **Reviewer Ruleset Modification Restriction & Scoped `SECURITY DEFINER` RPC**:
   - Dropped `rulesets_reviewer_admin_update` and replaced it with `rulesets_admin_update` (`USING`/`WITH CHECK` strictly `public.current_user_role() = 'admin'`), blocking reviewers from updating `rule_manifest_json`, `ruleset_code`, `version_label`, `journey_code`, `is_synthetic`, `reviewed_by`, or `review_status`.
   - Added `public.flag_ruleset_source_impact(p_source_id uuid)` (`SECURITY DEFINER SET search_path = public, auth`, `REVOKE ALL FROM PUBLIC, anon, authenticated`, `GRANT EXECUTE TO regready_app_runtime, service_role`), validating `auth.uid()` and `public.user_profiles.role IN ('reviewer', 'admin')`, updating only `source_change_review_required` & `impacted_by_source_id` on matching journey/environment rulesets, and writing an append-only `public.audit_logs` record. Updated `PostgresKnowledgeRepository.flag_ruleset_source_change()` to invoke this RPC instead of raw table `UPDATE`.
3. **Hardened SourceVault Lifecycle Governance**:
   - Replaced `FOR ALL` policies on `regulatory_sources` and `source_clauses` with operation-specific `INSERT` and `UPDATE` policies (`regready_app_runtime` only, `reviewer`/`admin` only) and zero `DELETE` policies.
   - Added `enforce_regulatory_source_governance()` (`BEFORE INSERT OR UPDATE OR DELETE`) and `preserve_source_clauses_immutability()`: enforces `draft` entry and valid transitions (`draft -> reviewed|rejected`, `reviewed -> active|rejected|superseded`, `active -> superseded`), requires `reviewed_by`, `activated_by`, and `activated_at` for `active`, forbids `external_research_non_runtime` activation, freezes core source metadata and non-draft clause text/hashes, forbids deletion, and blocks self, cross-environment, cross-journey, or cyclic (`WITH RECURSIVE` up to depth 128) `superseded_source_id` references.
   - Added atomic `complete_source_supersession()` transaction across PostgreSQL lifecycle transition steps and ruleset flagging.
4. **Scoped Source & Clause Read Isolation (Replacing Broad `0002` `auth.uid() IS NOT NULL`)**:
   - Replaced `regulatory_sources_read_auth` and `source_clauses_read_auth`: `reviewer`/`admin` retain full administrative visibility; applicants (`msme_applicant`) see only active `synthetic_dev` non-research sources/clauses for `SYNTHETIC-MSME-REG-2026` (or matching owned case journeys), plus `superseded` sources exclusively when linked to an authorized decision on an owned/assigned case via `public.has_historical_source_access(uuid)` (`SECURITY DEFINER SET search_path = public, auth`). Data API (`authenticated`) remains `SELECT`-only per `0004`.
5. **Composite Document-to-Case Integrity & Extraction Provenance Triggers**:
   - Added `uq_documents_id_case UNIQUE (id, case_id)` on `public.documents` and enforced composite FKs `(document_id, case_id)` on `public.document_extractions`, `(storage_document_id, case_id)` on `public.case_evidence_submissions` (`ON DELETE SET NULL (storage_document_id)`), and `(source_document_id, case_id)` on `public.business_fact_versions`.
   - Installed `prevent_document_identity_mutation()`, `prevent_evidence_submission_reassignment()`, and `preserve_document_extraction_provenance()` triggers blocking document/case reassignment and protecting extracted evidence (`discrepancies_json` modifications by non-owner reviewers are blocked so reviewers can update only disposition columns `reviewed_status`, `reviewed_by`, `confidence_notes` under their authenticated `auth.uid()`).
6. **Caller-Bound `PostgresKnowledgeRepository` Reads**:
   - Required `principal: AuthPrincipal` across `KnowledgeRepository` (`list_sources`, `get_source`, `list_clauses`, `query_hybrid_sql`) and executed all `PostgresKnowledgeRepository` reads strictly inside `least_privilege_rls_transaction()` (`RESET ROLE; DISCARD ALL;`), removing all unauthenticated/role-only reads.

- **Runtime Compatibility, DocIntel Parity & Historical Citation Updates (`0006` Gate)**:
  7. **SourceVault Explicit `INSERT` / `UPDATE` + `FOR UPDATE` Locking + Actor Provenance**: Replaced `ON CONFLICT DO UPDATE` source lifecycle writes in [knowledge_repo.py](file:///d:/EY-Hackathon/backend/app/repositories/knowledge_repo.py) with explicit `create_draft_source()` (`INSERT`) and `transition_source_status()` / `complete_source_supersession()` (`SELECT ... FOR UPDATE` + explicit `UPDATE ... WHERE id=%s AND review_status=%s`, supporting two-person `draft -> reviewed -> active` separation and rejecting mutated immutable fields at the repository boundary). Set `SET search_path = public, auth` and caller `auth.uid()`/`current_user_role()` enforcement on `reviewed_by` & `activated_by` inside `enforce_regulatory_source_governance()`.
  8. **DocIntel Schema & Repository Parity**: Placed `extracted_text`, `ocr_backend_used`, `quality_warnings_json`, `discrepancies_json`, `prompt_injection_flagged`, `source_facts_json`, `page_numbers_json`, `bounding_boxes_json`, and `confidence_notes` on `public.document_extractions` (matching `PostgresCaseRepository` persistence/hydration), kept file/scan geometry (`page_count`, `image_width`, `image_height`, `is_scanned`) on `public.documents`, locked `discrepancies_json` against reviewer tampering (`preserve_document_extraction_provenance()`), and enforced `doc:<evidence_id>` -> `storage_document_id` -> `business_fact_versions.source_document_id` ownership resolution without silently nulling cross-case references.
  9. **Exact Structured Historical Citations & Atomic Invalidation**: Added append-only `public.readiness_pack_source_citations` (with `uq_readiness_packs_id_case` + `fk_readiness_pack_citations_pack_case`), removed `payload_json::text LIKE` and unversioned `sc.clause_ref` string matching from `public.has_historical_source_access(uuid)` (requiring exact relational `source_id` / clause UUID links), extended `public.flag_ruleset_source_impact(uuid)` to atomically invalidate `current`/`draft` `readiness_packs` and emit per-pack `audit_logs` inside the same database transaction, and added fail-closed pack invalidation checks during `PostgresCaseRepository._hydrate_case()`.

### Verification Status & Limitations
- **Executed Locally & on GitHub Actions PostgreSQL 17 CI (`49722253644`, commit `2136f54148db133631a01f08965dafd8c919e34c`)**:
  - `cd backend; .\.venv\Scripts\ruff check app tests scripts`: **Passed (`0` issues)**.
  - `cd backend; .\.venv\Scripts\pytest tests --ignore=tests/live --ignore=tests/db_integration -q`: **`104 passed in 4.99s`** (`backend-verify` job also **passed**).
  - `cd frontend; npm run typecheck; npm run build`: **Passed** (`0` TS errors, `dist/` built cleanly; `frontend-verify` job also **passed**).
  - `cd frontend; npx playwright test`: **`20 passed in 41.1s`** (`Desktop Chrome` + `Pixel 7` mobile; also **passed** in `frontend-verify`).
  - `docker compose config -q`: **Exit code `0`**.
  - `cd backend; .\.venv\Scripts\python scripts\db_migrate.py --dry-run`: **Passed** against remote `PostgreSQL 17.12` on port `5432` (`0006` detected `pending` at SHA-256 `208ab095af6e86edf9409623dbf027b4509acb530c6188932009a45f99a7ce9d`; `0001`–`0005` untouched).
  - Isolated CI PostgreSQL 17 + `pgvector` container (`postgres-17-migration-verify`, `pgvector/pgvector:pg17` TLS `verify-full`): Applied fresh `0001`–`0006`, upgraded `0001`–`0005 -> seeded SYN-UPGRADE-PRE0006 -> 0006`, and executed `pytest tests/db_integration/test_postgres17_0006_runtime.py`: **`3 passed in 3.99s`** (TLS `verify-full`, pooled `DISCARD ALL`, triggers, SourceVault lifecycle & full 5-effect post-activation rollback, composite FKs, RLS isolation, DocIntel persistence, atomic pack invalidation, exact historical citations, hybrid SQL, and cold `uvicorn` process survival).
- **Remaining Limitations**:
  - Remote `SUPABASE_PG_SSLROOTCERT` (`prod-ca-2021.crt`) is not provisioned locally on Windows, so remote Supabase connections use `sslmode=require` encryption (`sslmode=verify-full` verified only against the CI container).
  - `0006` has **not** yet been executed remotely (`--apply` awaits explicit approval), and live remote HTTPS provider/storage tests were not re-run in this offline + PG17 CI cycle.

---

**Ready for Final User Approval**: Run `cd backend; .\.venv\Scripts\python scripts\db_migrate.py --apply` **only upon explicit user approval** of SHA-256 `208ab095af6e86edf9409623dbf027b4509acb530c6188932009a45f99a7ce9d`.
