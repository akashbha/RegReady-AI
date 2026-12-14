# RegReady AI — Sanitized Connectivity & Migration `0006` Preflight Review Report

> **Review Date**: `2026-12-14`  
> **Target Environment**: `SYNTHETIC-MSME-REG-2026` (Supabase project `regready-ai`, Mumbai `ap-south-1`, `PostgreSQL 17.12`)  
> **Execution Status**: **STOPPED AT APPROVAL GATE (`0006` NOT APPLIED REMOTELY)**

---

## 1. Sanitized Connectivity & DNS Diagnostics

All probes ran read-only with zero credential or URI exposure and without disabling OS firewalls/antivirus or switching pooled session execution to transaction pooling (`6543`).

| Check | Target Host / Port | Observed Result | Classification |
|---|---|---|---|
| **DNS (`supabase.co` REST/Auth)** | `nugaungevgeieimbczds.supabase.co` | `A`: `104.18.38.10`, `172.64.149.246`; `AAAA` NAT64: `64:ff9b::6812:260a`, `64:ff9b::ac40:95f6` | **Healthy** |
| **DNS (Direct DB)** | `db.nugaungevgeieimbczds.supabase.co` | `AAAA` (IPv6-only): `2406:da1a:109c:2601:ccd4:3d53:c84:a617` | **Healthy (IPv6)** |
| **DNS (Session Pooler)** | `aws-0-ap-south-1.pooler.supabase.com` | `CNAME` ELB -> `A`: `3.111.105.85`, `65.0.195.55`; `AAAA` NAT64: `64:ff9b::36f:6955`, `64:ff9b::4100:c337` | **Healthy** |
| **TCP `443` + HTTPS APIs** | `nugaungevgeieimbczds.supabase.co:443` | `TcpTestSucceeded = True`; `/auth/v1/health` -> `HTTP 200` (`GoTrue v2.199.0`); `/rest/v1/` without bearer -> fail-closed `HTTP 401` | **Healthy (TLS)** |
| **TCP `5432` (Session Pooler)** | `aws-0-ap-south-1.pooler.supabase.com:5432` | `TcpTestSucceeded = True` via Ethernet NAT64 (`64:ff9b::36f:6955`), intermittent timeouts observed earlier under multi-address IPv6/IPv4 failover across dual active interfaces (`Ethernet` dual-stack + `WiFi` `172.17.0.169` IPv4-only) | **Reachable (Intermittent Dual-Stack Timing)** |
| **TCP `6543` (Tx Pooler)** | `aws-0-ap-south-1.pooler.supabase.com:6543` | `TcpTestSucceeded = True` (not used; session pooler `5432` retained) | **Reachable (Unused)** |
| **Direct PostgreSQL Handshake** | `DATABASE_URL` (`postgres`) & `APP_DATABASE_URL` (`regready_app_runtime`) | **Both Connected** to DB `postgres` port `5432`, `ssl_in_use = True` (`sslmode=require`), `PostgreSQL 17.12` | **TLS + Auth Healthy** |
| **Migration Preflight (`--dry-run`)** | `backend/scripts/db_migrate.py --dry-run` | Completed cleanly: `existing_public_table_count = 24`, `0001`–`0005` `already_applied` (exact SHA-256 match), `0006` `pending` | **Ready for Approval** |

### Network Root Cause & Safe Windows Troubleshooting Notes
- Previous intermittent timeouts occurred at the **network transport/dual-homed routing layer** (not DNS, TLS, or PostgreSQL auth): this host simultaneously binds dual-stack NAT64 `Ethernet` (`2409:...` / `64:ff9b::/96`) and IPv4-only `WiFi` (`172.17.0.169`), causing multi-address failover delays across 4 pooler IPs under short socket connect timeouts.
- If timeouts reoccur on Windows without disabling firewall/antivirus: (1) use a single active uplink (`Ethernet` or `WiFi`, avoiding simultaneous split routing), (2) verify corporate/hotspot NAT allows outbound TCP `5432` or add a specific outbound allow rule for `3.111.105.85` / `65.0.195.55` TCP `5432` rather than disabling Windows Defender Firewall, (3) avoid switching `DATABASE_URL` to port `6543` since session advisory locks (`pg_try_advisory_lock`) and `RESET ROLE; DISCARD ALL;` rely on session pooling (`5432`).

---

## 2. Migration `0006` Security & Compatibility Review Report

- **File**: [0006_phase4_knowledge_and_docintel.sql](file:///d:/EY-Hackathon/supabase/migrations/0006_phase4_knowledge_and_docintel.sql) (`196` lines, `10,451` bytes)
- **Recalculated SHA-256 Digest**: `207d0dd9819f28e3c1a1cc8d735d4feb295b15347669758df461607dc4c70d6d`
- **Previously Applied Migrations `0001`–`0005`**: Verified unmodified and checksum-matched in remote `public.schema_migrations`:
  - `0001_initial_schema.sql`: `06b802d59d43fa73910145288ca0771d8c789c2858e6c25b3e2f1918c95eae75`
  - `0002_rls_and_storage.sql`: `037f8bd744c6e492291451587df0a774993b9f379434bf356722f57e0fec11f3`
  - `0003_phase2_hardening.sql`: `a8772d1d5c8a65ea85613ca96fb5c38b1a6827b020b4f6a8519ed49bc5d692ec`
  - `0004_phase25_persistence_and_least_privilege.sql`: `64c584635682218f3c1b602184833d4b3963e920c88c70ac5c28578085478d47`
  - `0005_evidence_graph_constraints_and_synthetic_ruleset.sql`: `9a9eabe6a5229fb0ebcfe458c07c4d81ca179b076f614a45171ea057637ce6c3`

### Issues Found & Resolved in Staged `0006` Before Approval
1. **CHECK Constraint Conflict (`documents_intake_status_check`)**: `0001` restricted `documents.intake_status` to `('uploaded','scanning','extracted','rejected','failed')`, whereas Stage C DocIntel persists `'extracted_pending_review'`, `'conflict_detected'`, `'accepted'`, and `'extraction_failed'`. `0006` now updates `documents_intake_status_check` safely.
2. **Missing Reviewer Provenance Columns on `regulatory_sources`**: Added `reviewed_by uuid REFERENCES public.user_profiles(id)` and `review_notes text` so full SourceVault approval metadata persists cleanly in `PostgresKnowledgeRepository`.
3. **Missing Embedding Model/Dimension Pairing Check**: Added `chk_source_clauses_embedding_provenance CHECK (embedding IS NULL OR (embedding_dimension = 1536 AND embedding_model IS NOT NULL))`.
4. **Tightened Least-Privilege RLS Policies (`TO regready_app_runtime`)**:
   - Narrowed `documents_owner_update` and `document_extractions_owner_insert` strictly to `public.owns_case(case_id)` (preventing reviewers from overwriting raw applicant upload records while preserving `document_extractions_owner_update` for assigned reviewer `can_review_case(case_id)` disposition).
   - Split `rulesets` write policy into `rulesets_admin_insert` (`admin` only, matching `0002`) and `rulesets_reviewer_admin_update` (`reviewer` / `admin` strictly for `source_change_review_required` updates on source supersession).
   - Preserved `admin`-only `INSERT` on `evaluation_runs` and `evaluation_case_results` (`0002` parity).

### Full Compatibility & Security Audit Checklist
- **Existing Records & Backfill**: Live remote catalog shows `regulatory_sources = 0`, `source_clauses = 0`, `documents = 0`, and `rulesets = 1` (`RULESET-SYN-2026`, `is_synthetic = true`). New nullable columns or `NOT NULL DEFAULT` values apply without backfill errors or constraint violations.
- **Destructive SQL Check**: Zero `DROP TABLE`, `TRUNCATE`, `DELETE`, or column drops. `voice_processing_metrics` integer-to-`double precision` casts are lossless upgrades.
- **Embedding & HNSW Compatibility**: Preserves `vector(1536)` (`vector 0.8.2` installed in `public`), indexes `hnsw (embedding vector_cosine_ops)`, and adds generated `search_tsv_simple` GIN index for Devanagari/Kannada/alphanumeric FTS alongside existing `search_tsv`.
- **Direct Data API (`authenticated`) Restriction**: Preserved `0004` read-only (`SELECT`) Data API grants across all workflow/SourceVault tables; all `0006` write policies target `TO regready_app_runtime` (`NOBYPASSRLS`) enforcing `public.current_user_role()`, `owns_case()`, and `can_review_case()`.
- **Immutability Preserved**: `audit_logs` (`trg_audit_logs_immutable`) and `business_fact_versions` (`trg_business_fact_versions_immutable`) triggers remain untouched and append-only.
- **Transactional Runner Verification**: `db_migrate.py::apply_pending_migrations()` acquires `pg_try_advisory_lock(...)`, executes `m.sql_text` and `INSERT INTO public.schema_migrations` inside a single `conn.transaction()`, ensuring failed SQL cannot record a false migration row.

---

**Ready for Final User Approval**: Run `cd backend; .\.venv\Scripts\python scripts\db_migrate.py --apply` only upon explicit approval of SHA-256 `207d0dd9819f28e3c1a1cc8d735d4feb295b15347669758df461607dc4c70d6d`.
