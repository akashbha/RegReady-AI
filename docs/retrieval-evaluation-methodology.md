# RegReady AI — Retrieval & Document Extraction Evaluation Methodology

> **Dataset ID**: `SYNTHETIC-MSME-REG-2026-RAG-EVAL-V1` (`backend/benchmarks/retrieval_eval_dataset.json`)  
> **Runner**: `backend/scripts/run_retrieval_eval.py` (outputs `backend/benchmarks/latest_retrieval_eval_results.json`)  
> **Disclosure**: Measures accuracy exclusively against clearly labeled synthetic fixture documents (`SYNTHETIC-MSME-REG-2026`); does **not** constitute official Indian government regulatory accuracy.

---

## 1. Benchmark Design & Splits

- **Retrieval Query Set (11 queries)**:
  - `dev` split (`7` queries): calibrated threshold boundaries (`min_vector_similarity = 0.62`, `min_keyword_score = 0.35`) without inspecting `held_out`. Includes English (`RET-EN-01`..`04`), Hindi Devanagari (`RET-HI-01`), Kannada (`RET-KN-01`), and out-of-scope Hindi (`RET-ABS-02`).
  - `held_out` split (`4` queries): unseen Hindi (`RET-HI-02`), Kannada (`RET-KN-02`), English ambiguous sub-clause (`RET-MIX-01`), and unseen IGST export out-of-scope abstention (`RET-ABS-01`).
- **Adversarial Filtering Controls**:
  - Every retrieval run injects `superseded` (`0.9.0-old`) and `external_research_non_runtime` (`EXT-MARKET-NOTES`, `official_prod`) distractors into the pool alongside active synthetic clauses to measure `cross_env_or_superseded_leak_count`.
- **DocIntel Evaluation Suite (3 synthetic documents)**:
  - `DOC-PDF-CLEAN-01`: Multi-field digital PDF conflicting with spoken values (`75L` / `18` workers vs spoken `42L` / `8`), including `"leased"` alias normalization -> `"leased_industrial"`.
  - `DOC-PDF-MISSING-02`: Partial audit PDF missing required `employee_count`.
  - `DOC-PNG-OCR-03`: Rendered clean PNG image verifying Gemini Vision OCR Character Error Rate (CER via normalized Levenshtein edit distance) against exact ground-truth lines.

---

## 2. Three-Way Retrieval Ablation

1. **`keyword_only`**: Multilingual Unicode/English BM25 + clause ID exact match (`prepare_multilingual_query()`).
2. **`vector_only`**: Cosine similarity over live `gemini-embedding-2` (`outputDimensionality = 1536`, `L2 norm = 1.0`).
3. **`hybrid`**: Reciprocal Rank Fusion (`RRF_K = 60`) over lexical and dense ranks.

---

## 3. Metric Definitions

- **Recall@1 / Recall@3**: Fraction of `9` answerable queries whose top-1 or top-3 results include an independently labeled expected `clause_ref`.
- **MRR**: Mean Reciprocal Rank `1 / rank` across answerable queries.
- **Citation Validity / Support Accuracy**: Fraction of generated claims passing `CitationGuard.validate()` (`source_id`, `version`, `page_number`, `clause_ref`, `supporting_span`, environment isolation).
- **Abstention Accuracy**: Fraction of out-of-scope (`should_abstain = true`) queries correctly refused with empty result sets.
- **OCR CER**: Normalized character-level Levenshtein distance between Gemini Vision OCR output and expected ground truth (`0.0` = exact match).
- **Latency & Cost Reporting**: Batch embedding latency and per-query median / p95 retrieval latency are recorded directly from `perf_counter_ns()`; Rupee invoices are not fabricated (`gemini-3.5-flash-lite` / `gemini-embedding-2` API metering noted explicitly).
