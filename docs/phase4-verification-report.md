# RegReady AI — Phase 4 Stage A Closure, Stage B & Stage C Verification Report

> **Date**: `2026-12-16`  
> **Project**: `RegReady AI` — EY Techathon 7.0 ("AI for Every Business")  
> **Active Environment**: `SYNTHETIC-MSME-REG-2026` (`ORGANIZER_JOURNEY_CONFIRMED = false`, zero real regulations invented)  
> **Migration Status**: **CLOSED — MIGRATION `0006` APPLIED & VERIFIED REMOTELY** ([0006_phase4_knowledge_and_docintel.sql](file:///d:/EY-Hackathon/supabase/migrations/0006_phase4_knowledge_and_docintel.sql): `869` lines, `37,960` bytes, SHA-256 `208ab095af6e86edf9409623dbf027b4509acb530c6188932009a45f99a7ce9d` recorded in live `regready-ai` `public.schema_migrations`; Phase 5 not started).

---

## 1. Functionality Genuinely Implemented (Stage A Closure + Stage B + Stage C)

### Stage A Closure (Storage Security & DB Hardening)
- **FastAPI-Controlled Private Document Storage**: Kept `storage.objects` default-deny (`manual_storage_policies.sql` **not** applied). Added `PrivateDocumentStorage` / `SupabasePrivateStorageAdapter` (`backend/app/adapters/storage.py`) using backend secret isolation, server-scoped paths (`owner_user_id/case_id/document_id/filename`), `x-upsert=false`, compensating `delete_object()` rollback if PostgreSQL write fails, bounded `5–60s` signed download URLs (`?token=` redaction in `redact_secrets()`), and authorized proxy downloads (`/cases/{case_id}/files/{doc_id}/download`).
- **Reviewer Assignment Revocation & Substitution Checks**: Extended `/escalations/assign` to accept `assigned_reviewer_id: null` cleanly, checked strict `doc.case_id == case_id` on single-document lookup/extraction/signing, and tightened filename path-traversal rejection in `validate_upload_metadata_and_magic_bytes()`.
- **CA & `0005` Documentation**: Updated [phase2.5-verification-report.md](file:///d:/EY-Hackathon/docs/phase2.5-verification-report.md), [database-schema.md](file:///d:/EY-Hackathon/docs/database-schema.md), and [threat-model.md](file:///d:/EY-Hackathon/docs/threat-model.md) with `SUPABASE_PG_SSLROOTCERT` `verify-full` setup and `0005` review.

### Stage B Closure (Voice Decode, Telemetry & Honest Benchmarks)
- **Verified In-Process Audio Decoder Across All 5 Formats**: Installed `av==16.1.0` (`ffmpeg 9.0.2`), `imageio-ffmpeg==0.8.2`, and `numpy==2.5.5` into `backend/.venv`. `audio.py` decodes `WAV`, `WebM/Opus`, `OGG/Vorbis`, `MP3`, and `MP4/AAC` in-process via `PyAV`, validating real decoded duration, sample rate, channel count, and RMS silence threshold (`decoder_backend = "pyav_ffmpeg"`).
- **Sub-Millisecond Deterministic Telemetry & Retry Counters**: Switched `rule_latency_ms` (`PathDeltaEngine`), `confirmation_latency_ms`, and `db_latency_ms` to `time.perf_counter_ns()`, surfaced `provider_retry_count` on `SarvamSpeechAdapter` / `ConfigurableLLMAdapter`, and updated [phase3-verification-report.md](file:///d:/EY-Hackathon/docs/phase3-verification-report.md) to report the honest **`17/20` (`85.0%`)** generated-audio outcome (explicitly including 3 upstream Gemini HTTP `503` failures).
- **Consenting Human Audio Workflow**: Created [HUMAN_RECORDING_GUIDE.md](file:///d:/EY-Hackathon/backend/benchmarks/HUMAN_RECORDING_GUIDE.md) and [collect_human_voice_sample.py](file:///d:/EY-Hackathon/backend/scripts/collect_human_voice_sample.py). Zero human speech samples have been fabricated (`human_voice_recordings_count = 0`, status `pending_consenting_speakers`).

### Stage C (Knowledge Engine, Hybrid RAG, CitationGuard & DocIntel)
- **SourceVault Governance (`knowledge_engine/source_vault.py`, `knowledge_repo.py`)**: Full `draft -> reviewed -> active -> superseded | rejected` state machine; reviewer/admin RBAC (`403` for applicants); duplicate SHA-256 hash & `(source_code, version_label)` rejection (`422`); strict synthetic/official environment isolation; and source superseding (`detect_source_update_impact`) flagging impacted rules and invalidating outdated readiness packs.
- **PDF Ingestion & Scanned OCR (`knowledge_engine/ingestion.py`, `ocr.py`)**: Installed `pymupdf==1.28.2`, `pillow==12.3.0`, `pytesseract==0.3.13`. Clause-aware parser preserves statutory thresholds alongside `Exception:`/provisos, tables, footnotes, parent references, and word bounding boxes; scanned pages dispatch to `GeminiVisionOCRBackend` or `TesseractOCRBackend` and explicitly report `unreadable_pages` when OCR is absent.
- **Verified Embeddings (`knowledge_engine/embeddings.py`, `llm_adapter.py`)**: Configured `gemini-embedding-2` with `outputDimensionality = 1536` matching `source_clauses.embedding vector(1536)` natively (`L2 norm = 1.0`, zero padding or truncation), blocking dimension mismatches and deduplicating chunk hashes.
- **Hybrid RAG & CitationGuard (`retrieval.py`, `citation_guard.py`)**: Implements BM25/`tsvector` (`english` + `simple` FTS) + dense cosine + RRF (`k=60`) with `build_pgvector_hybrid_sql()` and `LocalHybridRetriever` parity, dev-calibrated abstention cutoffs (`min_vector_similarity = 0.62`, `min_keyword_score = 0.35`), active-source/effective-date/environment filtering, strict `CitationGuard.validate()` (page, version, clause, span, and exact-quote vs paraphrase classification + conflict warnings), and prompt-injection guards.
- **DocIntel & Speech-to-Document Resolution (`doc_intel/extractor.py`, `knowledge_doc_service.py`)**: Validates PDF/JPEG/PNG bytes, inspects Pillow/NumPy image blur & contrast variance, flags wrong category / missing fields / PDF prompt injections, extracts candidate facts with bounding-box provenance without auto-satisfying rules, detects speech-vs-doc discrepancies with localized EN/HI/KN alerts, recomputes full `PathDeltaEngine` DAG on explicit override (and fixed stale resolved contradictions in `has_open_contradictions()`), and synthesizes optional Sarvam TTS conflict readback.
- **Upgraded UI Views (`frontend/src/pages/`)**: Connected `/documents`, `/sources`, `/pathway`, `/readiness`, and `/evaluation` cleanly to genuine backend APIs while preserving Phase 1–3 components.

---

## 2. Offline Automated Verification vs Live Verification vs Benchmarks

| Check Category | Exact Command & Environment | Observed Result |
|---|---|---|
| **Backend Lint (`ruff`)** | `cd d:\EY-Hackathon\backend; .\.venv\Scripts\ruff check app tests scripts` | **Passed (`0` issues)** |
| **Offline Unit & API Pytest (Mocked Providers + In-Memory/Mocked Repo)** | `cd d:\EY-Hackathon\backend; .\.venv\Scripts\pytest tests --ignore=tests/live --ignore=tests/db_integration -q` | **`104 passed` in `7.67s`** (includes Stage A private storage ACLs, Stage B PyAV & normalizer tests, Stage C SourceVault explicit lifecycle & rollback, `doc:<evidence_id>` ownership & cross-case resolution, embedding provenance & dim checks, Hybrid RRF, CitationGuard, DocIntel conflict/blur/injection, caller-bound `PostgresKnowledgeRepository`, pool identity reset, and `0001`–`0006` SQL checks) |
| **PostgreSQL 17 + `pgvector` Isolated Container CI (`verify-full`)** | GitHub Actions `#13` [`49722253644`](https://github.com/akashbha/RegReady-AI/actions/runs/49722253644) (`postgres-17-migration-verify`, `pgvector/pgvector:pg17` on `2136f54`) | **All 3 CI Jobs Passed**: Fresh (`0001`–`0006`) & Upgrade (`0001`–`0005 -> seed -> 0006`) DB migrations applied via `db_migrate.py --apply`; `pytest tests/db_integration/test_postgres17_0006_runtime.py`: **`3 passed in 3.99s`** |
| **Frontend Typecheck & Production Build** | `cd d:\EY-Hackathon\frontend; npm run typecheck; npm run build` | **Passed (`0` TS errors, `dist/` built cleanly in `5.04s`)** |
| **Desktop & Mobile E2E Playwright (`phase1`–`phase4`)** | `cd d:\EY-Hackathon\frontend; npx playwright test` | **`20 passed` in `36.7s`** (`10` specs x `Desktop Chrome` & `Pixel 7` mobile against FastAPI `memory` repo & mocked external calls; CI `frontend-verify` also passed) |
| **Docker Compose Config Validation** | `docker compose config -q` | **Passed (`exit 0`)** |
| **Remote Migration Execution (`0006`) & Post-Apply Dry-Run** | `.\.venv\Scripts\python scripts\db_migrate.py --apply` followed by `--dry-run` (`aws-0-ap-south-1.pooler.supabase.com:5432`) | **Applied & Verified (`PostgreSQL 17.12` over TLS `sslmode=require`)**: `0001`–`0006` all `already_applied` matching exact SHA-256 (`0006` = `208ab095...9d`); `25` public tables (`all_rls_enabled=true`, `63` policies), `idx_source_clauses_embedding_hnsw`, GIN FTS indexes, `13` triggers, `8` key constraints, `regready_app_runtime` `NOBYPASSRLS`, private default-deny storage buckets |
| **Live Phase 4 Integration Suite (`tests/live/`)** | `cd d:\EY-Hackathon\backend; .\.venv\Scripts\pytest tests/live -v -s` | **`10 passed, 2 failed` in `132.95s`**: `4/4` `test_live_providers.py` passed (Sarvam STT/TTS + Gemini), `2/2` `test_live_rag_and_docintel.py` passed (`5432` pooler + Stage C SourceVault/OCR/RAG/DocIntel/PathDelta), `2/2` `test_stage_a_storage_live.py` passed (signed URLs + PG-role storage + reviewer revocation), `2/4` `test_stage_a_supabase_persistence.py` passed (`2` live Supabase `ES256` JWT decode tests failed `401` due to `-5h30m` Windows host UTC clock skew causing `PyJWT` `ImmatureSignatureError` on `iat`) |

---

## 3. Real Phase 4 Retrieval & DocIntel Benchmark Metrics (Synthetic Fixture Dataset)

Executed live via `cd d:\EY-Hackathon\backend; .\.venv\Scripts\python scripts\run_retrieval_eval.py --live` (`dataset_id = SYNTHETIC-MSME-REG-2026-RAG-EVAL-V1`, `11` queries across `7 dev` / `4 held_out`, plus `3` synthetic DocIntel fixtures, recorded to [latest_retrieval_eval_results.json](file:///d:/EY-Hackathon/backend/benchmarks/latest_retrieval_eval_results.json)):

- **Embedding Model**: `gemini-embedding-2` (`1536` dimensions natively, batch latency `3577.51 ms`).
- **Retrieval Three-Way Comparison**:

| Mode | Answerable (`9`) Recall@1 | Recall@3 | MRR | Citation Validity | Unsupported Rate | Abstention (`2` OOS) | Superseded/Ext Leaks | Median / p95 Latency |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `keyword_only` | `100.0%` | `100.0%` | `1.000` | `100.0%` | `0.0%` | `50.0%` (`1/2`) | `0` | `1.599 ms` / `1.897 ms` |
| `vector_only` | `100.0%` | `100.0%` | `1.000` | `100.0%` | `0.0%` | `100.0%` (`2/2`) | `0` | `1.572 ms` / `1.702 ms` |
| `hybrid` (RRF `k=60`) | `100.0%` | `100.0%` | `1.000` | `100.0%` | `0.0%` | `50.0%` (`1/2`) | `0` | `1.542 ms` / `1.633 ms` |

- **Observed Analysis**: On held-out out-of-scope query `RET-ABS-01` (`"IGST Section 16 zero-rated export bond lut procedure for software exporters"`), lexical term overlap on `"Section"`/`"exporters"`/`"units"` exceeded the dev-calibrated lexical threshold in `keyword_only` and `hybrid`, whereas pure `vector_only` (`gemini-embedding-2` cutoff `>= 0.62`) abstained cleanly on **both** `RET-ABS-01` and `RET-ABS-02` (`100.0%`). Reported unedited with held-out intact.
- **DocIntel Benchmark (`3` synthetic documents)**:
  - `field_extraction_accuracy`: **`1.0` (`100.0%`)**
  - `missing_field_detection_accuracy`: **`1.0` (`100.0%`)** (`DOC-PDF-MISSING-02`)
  - `contradiction_detection_accuracy`: **`1.0` (`100.0%`)** (digital PDF & Vision PNG)
  - `end_to_end_traceability_rate`: **`1.0` (`100.0%`)** (doc ID, page number, verbatim span)
  - `mean_ocr_cer` (Gemini Vision OCR on `DOC-PNG-OCR-03`): **`0.0187` (`1.87%` CER)**
  - **Token & Cost Metering**: Not fabricated into Rupee estimates without billing export; Gemini calls metered per API request.

---

## 4. Pending Human Participation, Security Limitations & Organizer Dependencies

1. **Pending Human Voice Evaluation**: `0` human-recorded audio samples captured locally (`human_voice_evaluation_status = "pending_consenting_speakers"`).
2. **Signed Download URL Revocation Window**: Once `/files/{doc_id}/signed-url` issues a Supabase Storage signed link (`5–60s` bounded expiry), revoking a reviewer assignment does not invalidate that token mid-window until TTL expiry (`30s` default); high-sensitivity downloads can enforce instant ACL revocation via `/files/{doc_id}/download`.
3. **Host Tooling & TLS CA Constraints**: TCP `5432` and `443` reachability are restored, while `sslmode=verify-full` with public `certifi` fails handshake verification against Supabase's private pooler CA (`SUPABASE_PG_SSLROOTCERT` / `prod-ca-2021.crt` not yet provisioned locally, so connections run encrypted over `sslmode=require`). Local `tesseract` traineddata (`eng`/`hin`/`kan`), `psql`, `supabase` CLI, and Docker Desktop engine remain absent/inactive (`GeminiVisionOCRBackend` covers trilingual EN/HI/KN OCR when connected).
4. **Organizer Journey Pending**: `ORGANIZER_JOURNEY_CONFIRMED` remains `false`; all UI/backend regulatory outputs remain visibly watermarked `SYNTHETIC-MSME-REG-2026`.

---

## 5. Applied Migration (`0006`) Summary

Applied to `regready-ai` via `cd backend; .\.venv\Scripts\python scripts\db_migrate.py --apply` after explicit approval:
- **File**: [0006_phase4_knowledge_and_docintel.sql](file:///d:/EY-Hackathon/supabase/migrations/0006_phase4_knowledge_and_docintel.sql) (`869` lines, `37,960` bytes)
- **Verified SHA-256**: `208ab095af6e86edf9409623dbf027b4509acb530c6188932009a45f99a7ce9d` (`already_applied` in live `public.schema_migrations`)
- **Summary of Applied Changes** (see [migration-0006-review-report.md](file:///d:/EY-Hackathon/docs/migration-0006-review-report.md) for full details):
  - Adds SourceVault governance columns (`reviewed_by`, `review_notes`, `permitted_use`, `review_status`, `journey_code`, `environment_classification`, `superseded_source_id`, `activated_by`, `activated_at`), `chk_regulatory_sources_synthetic_isolation`, `chk_regulatory_sources_superseded_not_self`, `chk_regulatory_sources_active_provenance`, operation-specific policies replacing `FOR ALL`, `enforce_regulatory_source_governance()` (with `SET search_path = public, auth` and authenticated `auth.uid()` checks on `reviewed_by` / `activated_by`) + `preserve_source_clauses_immutability()`, and narrowed `SELECT` policies (`public.has_historical_source_access(uuid)` backed by append-only `public.readiness_pack_source_citations` & UUID-matched `evidence_edges`/`regulatory_state_ledger`).
  - Extends `source_clauses` (`page_number`, `parent_clause_ref`, `clause_type`, `embedding_model`, `embedding_version`, explicit `IS NOT NULL` `chk_source_clauses_embedding_provenance`, `content_hash`, generated `search_tsv_simple` GIN index, and `hnsw (embedding vector_cosine_ops)` index preserving `vector(1536)`).
  - Enforces DocIntel columns on `public.document_extractions` (`extracted_text`, `ocr_backend_used`, `quality_warnings_json`, `discrepancies_json`, `prompt_injection_flagged`, `source_facts_json`, `page_numbers_json`, `bounding_boxes_json`, `confidence_notes`), file/scan geometry on `public.documents` (`page_count`, `image_width`, `image_height`, `is_scanned`), composite `(document_id, case_id)` / `(storage_document_id, case_id)` / `(source_document_id, case_id)` FKs via `uq_documents_id_case`, and immutability triggers (`prevent_document_identity_mutation`, `prevent_evidence_submission_reassignment`, `preserve_document_extraction_provenance`).
  - Restricts `rulesets` `INSERT` and `UPDATE` strictly to `'admin'`, extends `flag_ruleset_source_impact(uuid)` (`SECURITY DEFINER SET search_path = public, auth`) to atomically flag rulesets, invalidate `current`/`draft` `readiness_packs` (`status`, `invalidated_reason`, `invalidated_at`, `payload_json`), and insert per-pack + ruleset `audit_logs` inside the same database transaction, upgrades `voice_processing_metrics` latency columns to `double precision`, and keeps `0001`–`0005` untouched.

---

## 6. Phase 5 Readiness Assessment

Phase 4 Stage A closure, Stage B, Stage C application code, Migration `0006` remote execution on `regready-ai`, live Supabase catalog verification (`25` RLS-enabled tables, `63` public policies), live Phase 4 provider/RAG/DocIntel/Storage tests (`10/12` passed, with `2` ES256 `iat` failures explained by host `-5h30m` clock skew), offline regression (**`104/104`**), frontend build, Desktop/Mobile Playwright E2E (**`20/20`**), and isolated PostgreSQL 17 + `pgvector` CI (**run `49722253644`: `3/3` jobs & `3/3` PG17 runtime tests**) are complete. **Phase 5 has not started yet.**
