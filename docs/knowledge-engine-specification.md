# RegReady AI — Knowledge Engine, Embedding, Hybrid RAG & CitationGuard Specification

> **Status**: Implemented (Phase 4 Stage C)  
> **Active Environment**: `SYNTHETIC-MSME-REG-2026` (`ORGANIZER_JOURNEY_CONFIRMED = false`)  
> **Scope Boundary**: Zero live government portal connections; RAG retrieves and grounds explanations only and **never** executes regulatory rules or modifies confirmed business facts.

---

## 1. Subsystem Architecture

The Stage C Knowledge Engine (`backend/app/modules/knowledge_engine/`) and persistence repository (`backend/app/repositories/knowledge_repo.py`) compose five strictly isolated stages:

1. **PDF Ingestion & OCR Dispatch (`ingestion.py`, `ocr.py`)**
   - Uses `pymupdf==1.28.2` for reading-order block extraction, word-level bounding-box capture, table-to-Markdown normalization, and footnote scanning.
   - Detects scanned/image-only pages (`len(native_text) < 40` with images or empty text) and dispatches to a configured OCR backend (`GeminiVisionOCRBackend` via `gemini-3.5-flash-lite`, or `TesseractOCRBackend` when `tesseract` and `eng`/`hin`/`kan` traineddata exist).
   - Never fabricates text on unreadable pages: failures are logged in `ParsedPdfResult.unreadable_pages` and `extraction_failures`.
2. **Clause-Aware Legal Chunking (`ingestion.py`)**
   - `chunk_regulatory_document()` splits along statutory headings (`SYN-CL-*`, `Clause`, `Section`, `Rule`, numbered subsections) while keeping threshold conditions, exceptions (`Exception:`, `Provided that`), footnotes, cross-references, and Markdown tables together inside contiguous `SourceClauseChunk` objects.
   - Preserves parent hierarchy (`parent_clause_ref`), `page_number`, `clause_type`, and deterministic UTF-8 SHA-256 `clause_hash`.
3. **Configurable Multilingual Embedding (`embeddings.py`)**
   - `ConfigurableEmbeddingAdapter` invokes Google Gemini REST `:batchEmbedContents` with model **`gemini-embedding-2`** and explicit **`outputDimensionality: 1536`**, verified directly against `public.source_clauses.embedding vector(1536)` (`L2 norm = 1.0`, zero padding or truncation).
   - `validate_embedding_vector()` rejects non-1536 vectors, `NaN`/`Inf`, or zero-norm vectors (`embedding_dimension_mismatch`), preventing mixed incompatible embedding spaces.
   - SHA-256 text hashing deduplicates repeated clause/query embeddings (`skipped_duplicate_count`).
4. **Hybrid FTS + pgvector RRF Retrieval (`retrieval.py`, `knowledge_repo.py`)**
   - Enforces mandatory pre-scoring eligibility filters (`review_status == 'active'`, `permitted_use != 'external_research_non_runtime'`, exact `journey_code`, exact `environment_classification`, effective-date window `effective_date <= today`).
   - Preserves Kannada, Hindi, and English numeric thresholds identically during multilingual term expansion (`prepare_multilingual_query`).
   - Executes Reciprocal Rank Fusion (`k = 60`) over BM25/`tsvector` lexical ranking and dense cosine similarity:
     - **PostgreSQL Mode (post-`0006` approval)**: `PostgresKnowledgeRepository.query_hybrid_sql()` runs `build_pgvector_hybrid_sql()` using `search_tsv` (`english`), `search_tsv_simple` (`simple` for Devanagari/Kannada/alphanumeric tokens), `<=>` cosine distance on HNSW index `idx_source_clauses_embedding_hnsw`, and `1/(60+rank)` fusion.
     - **Offline / Evaluation Parity Mode**: `LocalHybridRetriever.retrieve()` executes exact RRF parity across `keyword_only`, `vector_only`, and `hybrid` modes and **abstains honestly** (`abstained=True`) when candidates fall below calibrated support cutoffs (`min_vector_similarity=0.62`, `min_keyword_score=0.35`).
5. **CitationGuard & Conflict Verification (`citation_guard.py`)**
   - Every claim emitted by `KnowledgeDocService.query_knowledge()` (`backend/app/services/knowledge_doc_service.py`) must pass `CitationGuard.validate()`.
   - Verifies exact `(source_id, clause_ref)` presence in retrieved passages, `review_status == 'active'`, exact environment match, exact `source_version` match, exact `page_number` match, and literal/dense span grounding in passage text.
   - Separately tags `exact_quote` vs `plain_language_paraphrase` vs `deterministic_rule_conclusion`.
   - Scans retrieved active passages for numeric threshold disagreements across clauses and flags explicit `SourceConflictWarning` (`suppressed=True`) instead of silently picking one interpretation.

---

## 2. Boundary Between RAG and Deterministic PathDelta

- **Allowed**: Answering user clarification questions about permitted clauses, linking rule clauses to SourceVault records, rendering verified citations on `/sources`, `/pathway`, and `/readiness`, and optional Sarvam TTS playback.
- **Prohibited**: Converting retrieved PDF text directly into executable Python/Pydantic rules without human review; allowing retrieved text (or prompt-injection payloads embedded in PDFs) to mutate `business_facts`, trigger approvals, or bypass `PathDeltaEngine`.
