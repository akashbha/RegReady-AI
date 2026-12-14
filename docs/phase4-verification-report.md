# RegReady AI — Phase 4 Stage A Closure, Stage B & Stage C Verification Report

> **Date**: `2026-12-14`  
> **Project**: `RegReady AI` — EY Techathon 7.0 ("AI for Every Business")  
> **Active Environment**: `SYNTHETIC-MSME-REG-2026` (`ORGANIZER_JOURNEY_CONFIRMED = false`, zero real regulations invented)  
> **Stop Gate**: **STOPPED BEFORE APPLYING REMOTE MIGRATION `0006`**. [0006_phase4_knowledge_and_docintel.sql](file:///d:/EY-Hackathon/supabase/migrations/0006_phase4_knowledge_and_docintel.sql) (`748` lines, `32,913` bytes, verified SHA-256 `46e0b1289bd97174c7fc3a1d058cf640b82b4f2d6001e13b89c23f9ce3b2955c`) awaits explicit user review and approval (detailed in [migration-0006-review-report.md](file:///d:/EY-Hackathon/docs/migration-0006-review-report.md)).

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
| **Offline Unit & API Pytest (Mocked Providers + In-Memory/Mocked Repo)** | `cd d:\EY-Hackathon\backend; .\.venv\Scripts\pytest tests --ignore=tests/live -v` | **`101 passed` in `4.62s`** (includes Stage A private storage ACLs, Stage B PyAV & normalizer tests, Stage C SourceVault, embedding provenance & dim checks, Hybrid RRF, CitationGuard, DocIntel conflict/blur/injection, caller-bound `PostgresKnowledgeRepository` checks, pool identity reset, and `0001`–`0006` SQL security checks) |
| **Frontend Typecheck & Production Build** | `cd d:\EY-Hackathon\frontend; npm run typecheck; npm run build` | **Passed (`0` TS errors, `dist/assets/index-B-2NeN98.js` built in `3.86s`)** |
| **Desktop & Mobile E2E Playwright (`phase1`–`phase4`)** | `cd d:\EY-Hackathon\frontend; npx playwright test` | **`20 passed` in `28.7s`** (`10` specs x `Desktop Chrome` & `Pixel 7` mobile against FastAPI `memory` repo & mocked external calls) |
| **Migration Preflight & PostgreSQL Connectivity (`5432`, Read-Only)** | `cd d:\EY-Hackathon\backend; .\.venv\Scripts\python scripts\db_migrate.py --dry-run` | **Passed (`PostgreSQL 17.12` over TLS `sslmode=require`)**: TCP `5432` & `443` reachable; `0001`–`0005` `already_applied` matching SHA-256; `0006` (`46e0b1289b...55c`) staged `pending` |
| **Prior Live HTTPS Providers + Private Storage + Section 6 Demo** | `cd d:\EY-Hackathon\backend; .\.venv\Scripts\pytest tests\live\test_live_providers.py tests\live\test_stage_a_storage_live.py tests\live\test_live_rag_and_docintel.py -k "not with_postgres_roles" -v -s` | **`7 passed, 1 deselected` in `52.32s`** (recorded prior to offline `0006` SQL security revisions; live `PostgresKnowledgeRepository` & PostgreSQL-role tests remain gated until `0006` `--apply` approval) |
| **Disposable Local PostgreSQL Container Check** | `docker info` + local `postgres`/`psql` check | **Unavailable Locally**: Docker Desktop Linux engine inactive and no local `postgres`/`psql` binary installed; live `0006` SQL execution awaits remote approval |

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

## 5. New Migration Awaiting Approval (`0006`)

Before running `cd backend; .\.venv\Scripts\python scripts\db_migrate.py --apply`, explicit approval is requested for:
- **File**: [0006_phase4_knowledge_and_docintel.sql](file:///d:/EY-Hackathon/supabase/migrations/0006_phase4_knowledge_and_docintel.sql) (`748` lines, `32,913` bytes)
- **Verified SHA-256**: `46e0b1289bd97174c7fc3a1d058cf640b82b4f2d6001e13b89c23f9ce3b2955c`
- **Summary of Hardened Changes** (see [migration-0006-review-report.md](file:///d:/EY-Hackathon/docs/migration-0006-review-report.md) for full details):
  - Adds SourceVault governance columns (`reviewed_by`, `review_notes`, `permitted_use`, `review_status`, `journey_code`, `environment_classification`, `superseded_source_id`, `activated_by`, `activated_at`), `chk_regulatory_sources_synthetic_isolation`, `chk_regulatory_sources_superseded_not_self`, `chk_regulatory_sources_active_provenance`, operation-specific policies replacing `FOR ALL`, `enforce_regulatory_source_governance()` + `preserve_source_clauses_immutability()` lifecycle/anti-cycle triggers, and narrowed `SELECT` policies (`has_historical_source_access(uuid)`).
  - Extends `source_clauses` (`page_number`, `parent_clause_ref`, `clause_type`, `embedding_model`, `embedding_version`, explicit `IS NOT NULL` `chk_source_clauses_embedding_provenance`, `content_hash`, generated `search_tsv_simple` GIN index, and `hnsw (embedding vector_cosine_ops)` index preserving `vector(1536)`).
  - Enforces composite `(document_id, case_id)` / `(storage_document_id, case_id)` / `(source_document_id, case_id)` FKs via `uq_documents_id_case` and installs immutability triggers (`prevent_document_identity_mutation`, `prevent_evidence_submission_reassignment`, `preserve_document_extraction_provenance`).
  - Restricts `rulesets` `INSERT` and `UPDATE` strictly to `'admin'`, introduces `flag_ruleset_source_impact(uuid)` (`SECURITY DEFINER SET search_path = public, auth`) writing `audit_logs` + updating impact flags only, upgrades `voice_processing_metrics` latency columns to `double precision`, and keeps `0001`–`0005` untouched.

---

## 6. Phase 5 Readiness Assessment

Phase 4 Stage A closure, Stage B, Stage C application code, expanded `0006` SQL/repository security hardenings, offline regression (**`101/101`**), frontend build, and Desktop/Mobile Playwright E2E (**`20/20`**) are complete and verified. **Phase 5 has not started.** Next authorized gate: approve & apply `0006` via `db_migrate.py --apply`, verify live PostgreSQL `PostgresKnowledgeRepository`, RAG abstention/eval dataset expansion, and live `PostgresCaseRepository` storage/role ACLs before beginning Phase 5.
