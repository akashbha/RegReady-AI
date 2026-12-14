# RegReady AI — Phase 2.5 (Stage A) Verification Report & Closure

> **Verification Date**: `2026-12-13` (Updated Stage A Closure: `2026-12-14`)  
> **Target Environment**: Supabase development project `regready-ai` (`ap-south-1` Mumbai, PostgreSQL `17.12` via Supavisor port `5432`)  
> **Regulatory Environment**: `SYNTHETIC-MSME-REG-2026` (`ORGANIZER_JOURNEY_CONFIRMED=false`)  
> **Confidentiality Guarantee**: Zero database passwords, full URIs, API keys, service secret keys, or bearer tokens are printed in this report.

---

## 1. Stage A Completion Status Summary

| Workstream | Outcome | Notes |
|------------|---------|-------|
| **DATABASE_URL & TLS Transport** | **Verified (`sslmode=require`; `verify-full` ready via CA)** | Stripped outer `[...]` template brackets, percent-encoded in gitignored `backend/.env`, `conn.pgconn.ssl_in_use = True`. Setting `SUPABASE_PG_SSLROOTCERT` upgrades both migration (`DATABASE_URL`) and runtime (`APP_DATABASE_URL`) connections to `sslmode=verify-full` cleanly. |
| **Migrations (`0001`–`0005`)** | **Verified Applied** | Transactional advisory-locked runner applied `0001`–`0005` cleanly; checksums verified against live `public.schema_migrations`. |
| **Remote Catalog & Extensions** | **Verified** | `24` tables in `public` (`24/24` `rowsecurity = true`), `pg_trgm 1.6`, `pgcrypto 1.3`, `vector 0.8.2`. |
| **Least-Privilege Runtime Role** | **Verified** | Routine operations use `regready_app_runtime` (`NOBYPASSRLS`, zero memberships, `SELECT`-only `authenticated` Data API on workflow tables). |
| **Persistent Repository (`PostgresCaseRepository`)** | **Verified** | Persists all Phase 2, Phase 3 & Storage `documents` metadata with pooled TLS connections, `DISCARD ALL`, `is_local=true` claims, optimistic `409`, and idempotency; never silently falls back to memory. |
| **Supabase Auth (`ES256`) & RLS Isolation** | **Verified** | 5 isolated test accounts verified real `ES256` JWKS + `iss`/`aud`/`exp` (`leeway=10`s), cross-user `403/404`, Data API tampering block, assigned/unassigned reviewer isolation, and immutable triggers. |
| **Backend Server Restart Survival** | **Verified** | Survived `uvicorn` `proc1` termination & `proc2` startup, plus post-restart `annual_turnover_inr` edit (`4,200,000.00` -> `7,500,000.00`) recomputing `PathDelta` and invalidating pack v1. |
| **Supabase Private Storage** | **Verified (FastAPI-Controlled Default-Deny)** | Both private buckets (`public=false`) enforce default-deny on `storage.objects` (`manual_storage_policies.sql` intentionally **not** executed). FastAPI [storage.py](file:///d:/EY-Hackathon/backend/app/adapters/storage.py) enforces ownership/assigned-reviewer authz, server paths, no-overwrite (`x-upsert=false`), DB rollback cleanup, `5..60s` signed URLs, token redaction, and authenticated download proxy. |

---

## 2. Migration Execution, Checksums & Migration `0005` Audit

- **Runner**: [db_migrate.py](file:///d:/EY-Hackathon/backend/scripts/db_migrate.py) (`--dry-run` / `--apply`).
- **Concurrency & Atomicity**: Uses PostgreSQL advisory lock `pg_try_advisory_lock(hashtext('regready_ai_schema_migrations'))`, executes each migration inside an isolated top-level transaction (`with conn.transaction()`), and records `(version, filename, checksum_sha256)` in `public.schema_migrations` only after SQL execution succeeds. Re-applying validates matching SHA-256 digests and aborts on mismatch.
- **Execution Note**: During initial `--apply`, `0001`–`0003` committed cleanly while `0004` aborted and rolled back atomically (`UndefinedObject: role "regready_app_runtime" does not exist`) prior to reordering role creation in `0004` before its grants; `0004` and `0005` then applied cleanly with zero partial state.
- **No Destructive Commands**: Zero resets (`supabase db reset` / `DROP SCHEMA` / `TRUNCATE`) were executed.

| Version | Filename | Bytes | Live `public.schema_migrations.checksum_sha256` | Applied At (UTC) | Status |
|---------|----------|-------|-------------------------------------------------|------------------|--------|
| `0001` | [0001_initial_schema.sql](file:///d:/EY-Hackathon/supabase/migrations/0001_initial_schema.sql) | `21,497` | `06b802d59d43fa73910145288ca0771d8c789c2858e6c25b3e2f1918c95eae75` | `2026-12-13T09:45:15.530416Z` | Applied |
| `0002` | [0002_rls_and_storage.sql](file:///d:/EY-Hackathon/supabase/migrations/0002_rls_and_storage.sql) | `11,868` | `037f8bd744c6e492291451587df0a774993b9f379434bf356722f57e0fec11f3` | `2026-12-13T09:45:16.087139Z` | Applied (`storage.objects` policies deferred with NOTICE) |
| `0003` | [0003_phase2_hardening.sql](file:///d:/EY-Hackathon/supabase/migrations/0003_phase2_hardening.sql) | `6,142` | `a8772d1d5c8a65ea85613ca96fb5c38b1a6827b020b4f6a8519ed49bc5d692ec` | `2026-12-13T09:45:16.307308Z` | Applied |
| `0004` | [0004_phase25_persistence_and_least_privilege.sql](file:///d:/EY-Hackathon/supabase/migrations/0004_phase25_persistence_and_least_privilege.sql) | `20,612` | `64c584635682218f3c1b602184833d4b3963e920c88c70ac5c28578085478d47` | `2026-12-13T09:45:45.766483Z` | Applied |
| `0005` | [0005_evidence_graph_constraints_and_synthetic_ruleset.sql](file:///d:/EY-Hackathon/supabase/migrations/0005_evidence_graph_constraints_and_synthetic_ruleset.sql) | `2,433` | `9a9eabe6a5229fb0ebcfe458c07c4d81ca179b076f614a45171ea057637ce6c3` | `2026-12-13T09:48:16.488104Z` | Applied |

### Detailed Review of Migration `0005_evidence_graph_constraints_and_synthetic_ruleset.sql`

- **Why Required**: Phase 2 domain models (`EvidenceGraphSnapshot` and `ConversationTurn`) emit node types (`conversation_evidence`, `rule_version`, `path_delta`, `readiness_output`), edge relationship `triggers`, and non-UUID synthetic identifiers (`turn:durability-0`, `RULE-SYN-...`), and `business_cases.active_ruleset_id` requires a valid foreign-key target in `public.rulesets` (`00000000-0000-4000-8000-202600000001`).
- **Exact Schema Changes**:
  - `public.evidence_edges`: added `external_from_id text`, `external_to_id text`, and `case_revision integer NOT NULL DEFAULT 0 CHECK (case_revision >= 0)`; widened `from_node_type`, `to_node_type`, and `relationship_type` CHECK constraints.
  - `public.conversation_turns`: added `external_turn_id text` for deterministic turn-ID mapping.
  - `public.rulesets`: idempotent seed `INSERT ... ON CONFLICT DO NOTHING` for `RULESET-SYN-2026` (`version_label='1.0.0-synthetic'`, `is_synthetic=true`, `environment_classification='synthetic_dev'`, `review_status='active'`).
- **Security Implications**: `RULESET-SYN-2026` is explicitly constrained by `chk_rulesets_synthetic_env_match` (`is_synthetic=true` AND `environment_classification='synthetic_dev'`), preventing activation under official or production ruleset contexts. External node/turn identifiers are non-executable text stored inside existing case-scoped RLS tables (`owns_case` / `can_review_case`).
- **Verification**: Checksum `9a9eabe6a5229fb0ebcfe458c07c4d81ca179b076f614a45171ea057637ce6c3` matches `public.schema_migrations` row `0005`, confirmed `"already_applied"` via `db_migrate.py --dry-run`. Any future Phase 4 Stage C migration (`0006`) will undergo preflight review and await explicit approval prior to remote execution.

---

## 3. SSL `verify-full` Verification & Certificate Setup

- Both migration connections (`use_app_runtime=False`, `DATABASE_URL`) and runtime connections (`use_app_runtime=True`, `APP_DATABASE_URL`) share `parse_database_url()` and `open_tls_connection()` in [app/db/\_\_init\_\_.py](file:///d:/EY-Hackathon/backend/app/db/__init__.py).
- **Verified Behavior**: Setting `SUPABASE_PG_SSLROOTCERT` to an existing PEM/CRT file automatically upgrades both `DATABASE_URL` and `APP_DATABASE_URL` to `sslmode=verify-full` (`test_ssl_verify_full_enforced_for_migration_and_runtime_when_ca_present`), and missing certificate files fail closed with `FileNotFoundError`.
- **Remaining Limitation & Exact Setup Instructions**: Supabase's pooler (`aws-0-ap-south-1.pooler.supabase.com`) rejects Mozilla `certifi` roots under `verify-full` without Supabase's root CA (`prod-ca-2021.crt`), so live connections currently enforce `sslmode=require` (`conn.pgconn.ssl_in_use = True`). To enable `verify-full`:
  1. Open **Supabase Dashboard -> `regready-ai` -> Project Settings -> Database -> SSL Configuration** and download `prod-ca-2021.crt` (or `prod-supabase.cer`).
  2. Save the certificate locally (e.g., `backend/certs/prod-ca-2021.crt`, outside Git) and set `SUPABASE_PG_SSLROOTCERT=certs/prod-ca-2021.crt` in `backend/.env`.
  3. Run `.\.venv\Scripts\python scripts\db_migrate.py --dry-run` and verify `"effective_sslmode": "verify-full"`.

---

## 4. Verified Live Database Catalog, Extensions & Least-Privilege Access

- **Public Tables**: `24` base tables in `public`, with **`24/24` having `rowsecurity = true`** (`0` unprotected tables); `50 CHECK`, `46 FK`, `24 PK`, `12 UNIQUE` constraints; `53` indexes; `54` policies; `7` non-internal triggers.
- **Installed Extensions**: `pg_trgm 1.6` (`public`), `pgcrypto 1.3` (`extensions`), `vector 0.8.2` (`public`), plus platform `pg_stat_statements 1.11`, `plpgsql 1.0`, `supabase_vault 0.3.2`, `uuid-ossp 1.1`.
- **`regready_app_runtime` (`LOGIN`, `NOBYPASSRLS`)**: Zero superuser/createdb/createrole/schema-`CREATE`/role-membership privileges; `INSERT, SELECT` only on immutable/append-only tables; `INSERT, SELECT, UPDATE` scoped by RLS on workflow tables; zero access to `public.schema_migrations`.
- **`authenticated` Data API Lockdown**: `SELECT`-only across workflow tables (`POST`/`PATCH`/`DELETE` via PostgREST rejected `401/403`); `user_profiles` self-insert/update cannot escalate `role`.
- **`SECURITY DEFINER` Helpers (`can_review_case`, `current_user_role`, `owns_case`)**: `prosecdef = true`, `search_path = public, auth`, `PUBLIC`/`anon` execute revoked.
- **Pooled Connection Hygiene**: Verified live `pg_backend_pid()` reuse via `pooled_tls_connection` with `prepare_threshold=None`, `RESET ROLE`, `DISCARD ALL` outside transactions, and transaction-local `is_local=true` claim reset (`''` between Applicant A and Applicant B).

---

## 5. Private Storage Architecture Decision, Authorization & Verification

- **Architecture Decision**: Direct client access to Supabase Storage remains **strictly default-deny** (`manual_storage_policies.sql` intentionally **not** applied). All uploads, metadata listings, short-lived signed URLs, and binary downloads execute strictly through authorized FastAPI routes ([storage.py](file:///d:/EY-Hackathon/backend/app/adapters/storage.py), [cases.py](file:///d:/EY-Hackathon/backend/app/api/v1/cases.py)) using server-only secret credentials.
- **Verified Private Buckets**:
  - `msme-documents`: `public = false`, `10 MiB` (`10485760`), MIME `['application/pdf', 'image/jpeg', 'image/png']`.
  - `readiness-artifacts`: `public = false`, `10 MiB` (`10485760`), MIME `['application/pdf', 'application/json']`.
- **Enforced Storage Controls & Tests**:
  - **Server-Scoped Paths & No Overwrite**: Paths are server-generated (`{owner_user_uuid}/{case_uuid}/{document_uuid}/{sanitized_basename}`); path traversal (`../`, `%2e%2e`, `/`, `\`, `\x00`) returns `400`, and `x-upsert: false` rejects overwrites.
  - **Pre-Storage Validation & DB Compensating Cleanup**: Ownership (`write=True`), `expected_revision`, MIME, size, and magic bytes run before upload; DB persistence failures invoke `storage.delete_object()` rollback cleanup leaving zero orphaned objects (`test_upload_authz_cross_case_substitution_reviewer_removal_and_db_cleanup`).
  - **Cross-User & Reviewer Isolation**: Cross-case `document_id` substitution returns `404`; unassigned reviewers and Applicant B are rejected (`403`/`404`); Admin reviewer assignment removal (`assigned_reviewer_id=None`) immediately revokes metadata, signed URL issuance, and proxy download access.
  - **Signed URL Limitation & Mitigation**: An issued Supabase signed URL remains valid until its TTL expires even if reviewer access is revoked mid-window. FastAPI mitigates this with bounded short TTL (`5..60s`, default `30s` — live `5s` URL expiry verified rejecting at `6.2s` in `test_live_supabase_storage_signed_expiry_no_overwrite_and_default_deny`), `?token=` regex redaction in `redact_secrets()`, non-token audit events, and an authenticated live-checked proxy route (`GET /api/v1/cases/{case_id}/files/{document_id}/download`).

---

## 6. Persistent Repository, Auth & Server-Restart Survival

- [PostgresCaseRepository](file:///d:/EY-Hackathon/backend/app/repositories/postgres_repo.py) persists and hydrates all Phase 2, Phase 3, and Stage A `public.documents` metadata rows (`CaseDocumentRecord`), enforcing fail-closed `ProviderUnconfiguredError` when `DEV_REPOSITORY_MODE=disabled` without `APP_DATABASE_URL`.
- **Auth Verification**: Verified real Supabase `ES256` JWKS (`verify_iss=True`, `verify_aud=True`, `verify_exp=True`, `leeway=10`s clock skew), forged/mismatched-issuer rejection (`401`), and `app_metadata.role` enforcement across 5 isolated development identities.
- **Restart Survival (`test_step8_and_step9_persistent_api_isolation_reviewer_and_real_server_restart`)**: Survived termination of `uvicorn` `proc1` and startup of `proc2`, followed by `annual_turnover_inr` edit (`4,200,000.00` -> `7,500,000.00`) recomputing `PATHWAY_STANDARD_REGISTRATION`, invalidating pack v1, and verifying persisted rows directly as `regready_app_runtime`.

---

## 7. Stage A Files Created or Modified

- **Storage, Transport, Repository & API**: [storage.py](file:///d:/EY-Hackathon/backend/app/adapters/storage.py), [providers.py](file:///d:/EY-Hackathon/backend/app/adapters/providers.py), [app/db/\_\_init\_\_.py](file:///d:/EY-Hackathon/backend/app/db/__init__.py), [security.py](file:///d:/EY-Hackathon/backend/app/core/security.py), [config.py](file:///d:/EY-Hackathon/backend/app/core/config.py), [supabase_adapter.py](file:///d:/EY-Hackathon/backend/app/adapters/supabase_adapter.py), [authority_bridge/\_\_init\_\_.py](file:///d:/EY-Hackathon/backend/app/modules/authority_bridge/__init__.py), [repositories/\_\_init\_\_.py](file:///d:/EY-Hackathon/backend/app/repositories/__init__.py), [postgres_repo.py](file:///d:/EY-Hackathon/backend/app/repositories/postgres_repo.py), [services/\_\_init\_\_.py](file:///d:/EY-Hackathon/backend/app/services/__init__.py), [voice_orchestrator.py](file:///d:/EY-Hackathon/backend/app/orchestration/voice_orchestrator.py), [cases.py](file:///d:/EY-Hackathon/backend/app/api/v1/cases.py), [db_migrate.py](file:///d:/EY-Hackathon/backend/scripts/db_migrate.py), [requirements.txt](file:///d:/EY-Hackathon/backend/requirements.txt), `.env.example`.
- **Migrations, Tests & Docs**: [0001](file:///d:/EY-Hackathon/supabase/migrations/0001_initial_schema.sql)–[0005](file:///d:/EY-Hackathon/supabase/migrations/0005_evidence_graph_constraints_and_synthetic_ruleset.sql), [manual_storage_policies.sql](file:///d:/EY-Hackathon/supabase/manual_storage_policies.sql) *(unused default-deny reference)*, [test_db_preflight.py](file:///d:/EY-Hackathon/backend/tests/test_db_preflight.py), [test_private_storage_security.py](file:///d:/EY-Hackathon/backend/tests/test_private_storage_security.py), [test_stage_a_supabase_persistence.py](file:///d:/EY-Hackathon/backend/tests/live/test_stage_a_storage_live.py), [playwright.config.ts](file:///d:/EY-Hackathon/frontend/playwright.config.ts), [database-schema.md](file:///d:/EY-Hackathon/docs/database-schema.md), [threat-model.md](file:///d:/EY-Hackathon/docs/threat-model.md), [implementation-tracker.md](file:///d:/EY-Hackathon/docs/implementation-tracker.md), [README.md](file:///d:/EY-Hackathon/README.md).

---

## 8. Remaining Limitations & Network Status Note

1. **PostgreSQL Port `5432` Outbound Reachability**: Verified locally at `2026-12-14` that HTTPS (`443`) endpoints (Supabase Auth, REST, Storage, Sarvam, Gemini) succeed while TCP `5432`/`6543` to `aws-0-ap-south-1.pooler.supabase.com` times out from the active network interface; full live DB storage+revocation runs require a network allowing outbound `5432`.
2. **Signed URL Post-Revocation Window & Proxy Option**: Signed URLs remain bearer capabilities for up to `5–60s` after reviewer unassignment; use the authenticated backend download proxy (`GET /api/v1/cases/{case_id}/files/{document_id}/download`) when zero revocation delay is required.
3. **TLS `verify-full` Certificate Pinning**: Connection encryption runs under `sslmode=require` until `prod-ca-2021.crt` is downloaded from Supabase Dashboard and set in `SUPABASE_PG_SSLROOTCERT`.
4. **Sync `_sync_children` Write Latency**: Sequential SQL statements across Mumbai Supavisor RTT take ~2.3–4.3s per `update_fact`; pipelining/`executemany` remains an optimization candidate.
5. **Local Container / CLI Tooling & Stage C Gate**: Docker Desktop daemon, `supabase` CLI, and `psql` remain unavailable locally; `0006` Phase 4 Knowledge/DocIntel migration requires explicit review/approval before remote application.

**Stage A Verdict**: **Stage A Security & Private Storage Closure Verified**. Ready to execute Stage B and Stage C implementation (stopping prior to remote `0006` migration execution).
