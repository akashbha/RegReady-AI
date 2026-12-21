"""Phase 7 Suite: 60-Query Hybrid RAG & CitationGuard Evaluation (dev vs held_out)."""

from __future__ import annotations

import hashlib
import json
import math
import time
from pathlib import Path
from typing import Any

from app.adapters.llm_adapter import ConfigurableLLMAdapter
from app.core.config import Settings
from app.modules.evaluation_harness import EvaluationCaseOutcome
from app.modules.evaluation_harness.metrics_utils import (
    latency_summary,
    precision_recall_f1,
    sha256_file,
    wilson_ci_95,
)
from app.modules.knowledge_engine import (
    EXPECTED_PGVECTOR_DIMENSION,
    CitationClaim,
    CitationGuard,
    ConfigurableEmbeddingAdapter,
    LocalHybridRetriever,
    PermittedUseClass,
    RegulatorySourceRecord,
    RetrievalMode,
    RetrievalQueryFilter,
    SourceClauseChunk,
    SourceEnvironmentClass,
    SourceReviewStatus,
    StatementClassification,
    build_synthetic_regulatory_pdf_bytes,
    chunk_regulatory_document,
    compute_sha256_hex,
    parse_pdf_document,
    prepare_multilingual_query,
)

DEFAULT_DATASET_PATH = (
    Path(__file__).resolve().parents[3] / "benchmarks" / "retrieval_eval_60_dataset.json"
)


def _offline_hash_trigram_projection_1536d(text: str) -> list[float]:
    """Deterministic lexical char-trigram projection into 1536-d unit vector (offline fallback).

    Strictly labeled as deterministic offline sparse-hash projection; live benchmarks use real
    Gemini 1536-d embeddings.
    """
    vec = [0.0] * EXPECTED_PGVECTOR_DIMENSION
    _, norm, _ = prepare_multilingual_query(text)
    clean = f" {norm.lower().strip()} "
    if len(clean) < 3:
        return vec
    for idx in range(len(clean) - 2):
        tri = clean[idx : idx + 3]
        h = int(hashlib.sha256(tri.encode("utf-8")).hexdigest()[:8], 16)
        bucket = h % EXPECTED_PGVECTOR_DIMENSION
        vec[bucket] += 1.0
    norm_val = math.sqrt(sum(v * v for v in vec))
    if norm_val > 1e-9:
        vec = [v / norm_val for v in vec]
    return vec


def _raw_rrf_without_guard(
    *,
    query: str,
    sources: list[RegulatorySourceRecord],
    chunks: list[SourceClauseChunk],
    query_embedding: list[float] | None,
    flt: RetrievalQueryFilter,
) -> tuple[list[str], float]:
    """Baseline Hybrid RRF WITHOUT abstention gate or CitationGuard (demonstrates false support)."""
    unfiltered_flt = flt.model_copy(
        update={
            "min_keyword_score": 0.0,
            "min_vector_similarity": 0.0,
            "min_meaningful_coverage": 0.0,
            "min_hybrid_vector_floor": 0.0,
            "bypass_abstention_gate": True,
        }
    )
    res = LocalHybridRetriever.retrieve(
        query=query,
        sources=sources,
        chunks=chunks,
        query_embedding=query_embedding,
        flt=unfiltered_flt,
        mode=RetrievalMode.HYBRID,
    )
    return [r.chunk.clause_ref for r in res.results], res.retrieval_latency_ms


async def evaluate_retrieval_suite(
    *,
    live: bool = False,
    settings: Settings | None = None,
    dataset_path: Path | None = None,
) -> dict[str, Any]:
    """Run fair 4-way retrieval comparison on identical corpus & 60 held-out/dev queries."""
    path = dataset_path or DEFAULT_DATASET_PATH
    raw = json.loads(path.read_text(encoding="utf-8"))
    queries = list(raw.get("retrieval_queries", []))

    pdf_bytes = build_synthetic_regulatory_pdf_bytes()
    active_src = RegulatorySourceRecord(
        source_code="SYNTHETIC-MSME-REG-2026",
        title="Synthetic Prototype MSME Registration & Inspection Fixture PDF",
        issuing_authority="RegReady Synthetic Fixture Board (NOT GOVT)",
        version_label="1.0.0-synthetic",
        checksum_sha256=compute_sha256_hex(pdf_bytes),
        permitted_use=PermittedUseClass.SYNTHETIC_DEV,
        review_status=SourceReviewStatus.ACTIVE,
        journey_code="SYNTHETIC-MSME-REG-2026",
        environment_classification=SourceEnvironmentClass.SYNTHETIC_DEV,
        is_synthetic=True,
        created_by="00000000-0000-4000-8000-000000000001",
    )
    # Distractor sources: superseded, draft, and wrong-environment/external-research
    superseded_src = active_src.model_copy(
        update={
            "source_id": "00000000-0000-4000-8000-000000000098",
            "version_label": "0.9.0-old",
            "review_status": SourceReviewStatus.SUPERSEDED,
        }
    )
    draft_src = active_src.model_copy(
        update={
            "source_id": "00000000-0000-4000-8000-000000000096",
            "version_label": "2.0.0-draft",
            "review_status": SourceReviewStatus.DRAFT,
        }
    )
    ext_research_src = active_src.model_copy(
        update={
            "source_id": "00000000-0000-4000-8000-000000000097",
            "source_code": "EXT-MARKET-NOTES",
            "version_label": "1.0.0",
            "permitted_use": PermittedUseClass.EXTERNAL_RESEARCH_NON_RUNTIME,
            "environment_classification": SourceEnvironmentClass.OFFICIAL_PROD,
            "is_synthetic": False,
        }
    )

    parsed = await parse_pdf_document(pdf_bytes)
    active_chunks = chunk_regulatory_document(pages=parsed.pages, source=active_src)
    superseded_chunks = chunk_regulatory_document(pages=parsed.pages, source=superseded_src)
    draft_chunks = chunk_regulatory_document(pages=parsed.pages, source=draft_src)
    # Deliberate keyword trap inside external_research_non_runtime / official_prod source
    trap_chunk = active_chunks[0].model_copy(
        update={
            "clause_id": "00000000-0000-4000-8000-000000000999",
            "source_id": ext_research_src.source_id,
            "clause_ref": "EXT-IGST-EXPORT-01",
            "section_title": "External IGST Zero-Rated Export & FEMA Notes",
            "clause_text": "IGST Section 16 LUT export FEMA ODI SEBI IPO official Udyam portal.",
            "clause_hash": compute_sha256_hex(b"trap-chunk"),
        }
    )

    all_sources = [active_src, superseded_src, draft_src, ext_research_src]
    all_chunks = active_chunks + superseded_chunks + draft_chunks + [trap_chunk]

    cfg = settings or Settings()
    vector_backend_label = "offline_deterministic_trigram_1536d"
    embedding_model_name: str | None = None
    embedding_tokens = 0
    embedding_latency_ms = 0.0
    query_vectors: dict[str, list[float]] = {}

    if live and cfg.is_llm_configured:
        llm = ConfigurableLLMAdapter(cfg)
        embedder = ConfigurableEmbeddingAdapter(cfg, llm)
        t_emb = time.perf_counter_ns()
        chunk_texts = [f"{c.clause_ref} {c.section_title}\n{c.clause_text}" for c in all_chunks]
        chunk_emb = await embedder.embed_texts(texts=chunk_texts, task_type="RETRIEVAL_DOCUMENT")
        for ch, txt in zip(all_chunks, chunk_texts, strict=True):
            ch.embedding = chunk_emb.vector_for_text(txt)
            ch.embedding_model = chunk_emb.model
            ch.embedding_dimension = chunk_emb.dimension
        q_emb = await embedder.embed_texts(
            texts=[q["query"] for q in queries], task_type="RETRIEVAL_QUERY"
        )
        embedding_latency_ms = round((time.perf_counter_ns() - t_emb) / 1_000_000.0, 2)
        for q in queries:
            vec = q_emb.vector_for_text(q["query"])
            if vec is not None:
                query_vectors[str(q["query_id"])] = vec
        vector_backend_label = "live_gemini_embeddings"
        embedding_model_name = q_emb.model
    else:
        for ch in all_chunks:
            ch.embedding = _offline_hash_trigram_projection_1536d(
                f"{ch.clause_ref} {ch.section_title} {ch.clause_text}"
            )
            ch.embedding_model = vector_backend_label
            ch.embedding_dimension = EXPECTED_PGVECTOR_DIMENSION
        for q in queries:
            query_vectors[str(q["query_id"])] = _offline_hash_trigram_projection_1536d(
                str(q["query"])
            )

    flt = RetrievalQueryFilter(
        journey_code="SYNTHETIC-MSME-REG-2026",
        environment_classification=SourceEnvironmentClass.SYNTHETIC_DEV,
        top_k=5,
        # Tuned only on dev split: in offline hash-trigram space cosine floor is lower than Gemini
        min_vector_similarity=0.62 if live else 0.16,
        min_hybrid_vector_floor=0.48 if live else 0.10,
    )

    strategies = [
        "keyword_only",
        "vector_only",
        "hybrid_raw_rrf",
        "hybrid_citation_guard",
    ]
    strategy_reports: dict[str, Any] = {}
    case_outcomes: list[EvaluationCaseOutcome] = []

    for strat in strategies:
        r1 = r3 = r5 = 0
        mrr_sum = 0.0
        prec3_sum = 0.0
        ans_total = 0
        abs_tp = abs_fp = abs_fn = 0
        cit_valid = cit_total = 0
        false_support = 0
        stale_leaks = 0
        env_leaks = 0
        draft_leaks = 0
        latencies: list[float] = []
        split_buckets: dict[str, dict[str, Any]] = {
            "dev": {"r1": 0, "r3": 0, "ans": 0, "abs_ok": 0, "abs_total": 0},
            "held_out": {"r1": 0, "r3": 0, "ans": 0, "abs_ok": 0, "abs_total": 0},
        }

        for q in queries:
            qid = str(q["query_id"])
            split = str(q["split"])
            expected = set(q["expected_clause_refs"])
            should_abs = bool(q["should_abstain"])
            qvec = query_vectors.get(qid)

            if strat == "hybrid_raw_rrf":
                refs, lat_ms = _raw_rrf_without_guard(
                    query=str(q["query"]),
                    sources=all_sources,
                    chunks=all_chunks,
                    query_embedding=qvec,
                    flt=flt,
                )
                abstained = len(refs) == 0
                raw_results = []
            else:
                mode = (
                    RetrievalMode.KEYWORD_ONLY
                    if strat == "keyword_only"
                    else RetrievalMode.VECTOR_ONLY
                    if strat == "vector_only"
                    else RetrievalMode.HYBRID
                )
                res = LocalHybridRetriever.retrieve(
                    query=str(q["query"]),
                    sources=all_sources,
                    chunks=all_chunks,
                    query_embedding=qvec,
                    flt=flt,
                    mode=mode,
                )
                refs = [r.chunk.clause_ref for r in res.results]
                abstained = res.abstained
                lat_ms = res.retrieval_latency_ms
                raw_results = res.results
                for r in raw_results:
                    if r.source.review_status == SourceReviewStatus.SUPERSEDED:
                        stale_leaks += 1
                    elif r.source.review_status == SourceReviewStatus.DRAFT:
                        draft_leaks += 1
                    if (
                        r.source.environment_classification != SourceEnvironmentClass.SYNTHETIC_DEV
                        or r.source.permitted_use == PermittedUseClass.EXTERNAL_RESEARCH_NON_RUNTIME
                    ):
                        env_leaks += 1

            latencies.append(lat_ms)

            if should_abs:
                split_buckets[split]["abs_total"] += 1
                if abstained:
                    abs_tp += 1
                    split_buckets[split]["abs_ok"] += 1
                else:
                    abs_fn += 1
                    false_support += 1
            else:
                ans_total += 1
                split_buckets[split]["ans"] += 1
                if abstained:
                    abs_fp += 1
                if refs and refs[0] in expected:
                    r1 += 1
                    split_buckets[split]["r1"] += 1
                if expected and expected.intersection(set(refs[:3])):
                    r3 += 1
                    split_buckets[split]["r3"] += 1
                if expected and expected.intersection(set(refs[:5])):
                    r5 += 1
                prec3_sum += len(expected.intersection(set(refs[:3]))) / float(
                    min(3, max(1, len(refs[:3])))
                )
                rr = 0.0
                for idx, ref in enumerate(refs, start=1):
                    if ref in expected:
                        rr = 1.0 / idx
                        break
                mrr_sum += rr

                guard_verdict_ok = False
                if strat == "hybrid_citation_guard" and raw_results and not abstained:
                    top = raw_results[0]
                    span = top.chunk.clause_text[:160].strip()
                    claim = CitationClaim(
                        claim_text=f"Clause {top.chunk.clause_ref}: {span}",
                        classification=StatementClassification.EXACT_QUOTE,
                        source_id=top.chunk.source_id,
                        source_version=top.source.version_label,
                        page_number=top.chunk.page_number,
                        clause_ref=top.chunk.clause_ref,
                        supporting_span=span,
                    )
                    guard = CitationGuard.validate(
                        proposed_explanation=claim.claim_text,
                        proposed_citations=[claim],
                        retrieved=raw_results,
                        expected_env=SourceEnvironmentClass.SYNTHETIC_DEV,
                    )
                    cit_total += 1
                    if guard.valid_citations and not guard.suppressed:
                        cit_valid += 1
                        guard_verdict_ok = True
                    else:
                        false_support += 1

            # Record detailed per-query outcomes cleanly for primary guarded strategy
            if strat == "hybrid_citation_guard":
                q_ok = (
                    abstained
                    if should_abs
                    else (
                        not abstained
                        and guard_verdict_ok
                        and bool(expected.intersection(set(refs[:3])))
                    )
                )
                case_outcomes.append(
                    EvaluationCaseOutcome(
                        scenario_code=qid,
                        scenario_category=f"rag.{q['category']}.{split}",
                        passed=q_ok,
                        status="passed" if q_ok else "failed",
                        latency_ms=int(round(lat_ms)),
                        actual_output={
                            "split": split,
                            "language": q["language"],
                            "should_abstain": should_abs,
                            "abstained": abstained,
                            "citation_guard_passed": None if should_abs else guard_verdict_ok,
                            "returned_refs": refs[:3],
                            "expected_refs": sorted(expected),
                        },
                        failure_reason=None
                        if q_ok
                        else (
                            f"Expected {sorted(expected) or 'ABSTAIN'}, "
                            f"got {'ABSTAIN' if abstained else refs[:3]} "
                            f"(guard_ok={guard_verdict_ok})"
                        ),
                    )
                )

        abs_prf1 = precision_recall_f1(abs_tp, abs_fp, abs_fn)
        strategy_reports[strat] = {
            "answerable_queries": ans_total,
            "abstention_queries": abs_tp + abs_fn,
            "recall_at_1": round(r1 / max(1, ans_total), 4),
            "recall_at_3": round(r3 / max(1, ans_total), 4),
            "recall_at_5": round(r5 / max(1, ans_total), 4),
            "mrr": round(mrr_sum / max(1, ans_total), 4),
            "precision_at_3": round(prec3_sum / max(1, ans_total), 4),
            "citation_validity_rate": round(cit_valid / max(1, cit_total), 4)
            if (strat == "hybrid_citation_guard" and cit_total > 0)
            else None,
            "citation_validation_status": (
                "citation_guard_span_verified"
                if strat == "hybrid_citation_guard"
                else "not_run_unvalidated_strategy"
            ),
            "false_support_rate": round(false_support / float(len(queries)), 4),
            "abstention_precision": abs_prf1["precision"],
            "abstention_recall": abs_prf1["recall"],
            "abstention_f1": abs_prf1["f1"],
            "stale_source_leaks": stale_leaks,
            "cross_env_leaks": env_leaks,
            "draft_leaks": draft_leaks,
            "latency": latency_summary(latencies),
            "splits": {
                sp: {
                    "recall_at_1": round(b["r1"] / max(1, b["ans"]), 4),
                    "recall_at_3": round(b["r3"] / max(1, b["ans"]), 4),
                    "abstention_recall": round(b["abs_ok"] / max(1, b["abs_total"]), 4),
                    "answerable": b["ans"],
                    "abstention": b["abs_total"],
                }
                for sp, b in split_buckets.items()
            },
            "recall_at_3_ci_95": wilson_ci_95(r3, ans_total),
        }

    guarded_passed = sum(1 for c in case_outcomes if c.passed)
    return {
        "suite_name": "rag_60_hybrid_and_citation_guard",
        "dataset_id": raw.get("dataset_id"),
        "dataset_version": raw.get("dataset_version"),
        "dataset_sha256": sha256_file(path),
        "vector_backend": vector_backend_label,
        "embedding_model": embedding_model_name,
        "embedding_tokens": embedding_tokens,
        "embedding_latency_ms": embedding_latency_ms,
        "total_queries": len(queries),
        "passed_queries": guarded_passed,
        "failed_queries": len(queries) - guarded_passed,
        "grounding_scope": "retrieved_supporting_spans_only",
        "generated_answer_grounding_evaluated": False,
        "grounding_note": (
            "CitationGuard validates retrieved supporting spans against active same-environment "
            "clauses; end-to-end LLM-generated prose grounding is not claimed here."
        ),
        "strategy_comparison": strategy_reports,
        "case_outcomes": case_outcomes,
    }
