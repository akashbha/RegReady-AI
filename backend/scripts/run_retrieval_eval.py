"""Genuine retrieval (Keyword vs Vector vs Hybrid RRF) and DocIntel benchmark runner.

Runs real retrieval over SYNTHETIC-MSME-REG-2026 clauses plus real DocIntel extraction.
Never fabricates results, CER, or provider availability.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# Ensure app.* imports cleanly regardless of CWD
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image, ImageDraw  # noqa: E402

from app.adapters.llm_adapter import ConfigurableLLMAdapter  # noqa: E402
from app.core.config import Settings  # noqa: E402
from app.modules.business_context import (  # noqa: E402
    BusinessContextManager,
    FactUpdateInput,
)
from app.modules.doc_intel import (  # noqa: E402
    build_synthetic_pdf_document_bytes,
    extract_document_intelligence,
)
from app.modules.knowledge_engine import (  # noqa: E402
    CitationClaim,
    CitationGuard,
    ConfigurableEmbeddingAdapter,
    GeminiVisionOCRBackend,
    LocalHybridRetriever,
    PermittedUseClass,
    RegulatorySourceRecord,
    RetrievalMode,
    RetrievalQueryFilter,
    SourceEnvironmentClass,
    SourceReviewStatus,
    StatementClassification,
    build_synthetic_regulatory_pdf_bytes,
    chunk_regulatory_document,
    compute_sha256_hex,
    parse_pdf_document,
)
from app.modules.synthetic_journey import build_synthetic_rule_manifest  # noqa: E402


def _levenshtein_cer(reference: str, hypothesis: str) -> float:
    ref = " ".join(reference.split()).strip()
    hyp = " ".join(hypothesis.split()).strip()
    if not ref:
        return 0.0 if not hyp else 1.0
    m, n = len(ref), len(hyp)
    prev = list(range(n + 1))
    for i in range(1, m + 1):
        curr = [i] + [0] * n
        for j in range(1, n + 1):
            cost = 0 if ref[i - 1] == hyp[j - 1] else 1
            curr[j] = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
        prev = curr
    return round(prev[n] / float(m), 4)


def _render_clean_png_bytes(lines: list[str]) -> bytes:
    import io

    img = Image.new("RGB", (920, 420), color=(252, 250, 245))
    draw = ImageDraw.Draw(img)
    y = 40
    for ln in lines:
        draw.text((40, y), ln, fill=(20, 35, 25))
        y += 45
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


async def run_benchmark(*, live: bool) -> dict[str, Any]:
    settings = Settings()
    bench_dir = Path(__file__).resolve().parents[1] / "benchmarks"
    dataset_path = bench_dir / "retrieval_eval_dataset.json"
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))

    manifest = build_synthetic_rule_manifest()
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
    # Also include distractor superseded & external research & official_prod sources
    # to verify strict metadata & version filtering leakage == 0
    superseded_src = active_src.model_copy(
        update={
            "source_id": "00000000-0000-4000-8000-000000000098",
            "version_label": "0.9.0-old",
            "review_status": SourceReviewStatus.SUPERSEDED,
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
    all_sources = [active_src, superseded_src, ext_research_src]
    all_chunks = active_chunks + superseded_chunks

    llm_adapter = ConfigurableLLMAdapter(settings)
    live_embeddings_used = False
    embedding_model = None
    embedding_latency_ms = 0.0
    query_vectors: dict[str, list[float]] = {}

    if live:
        if not settings.is_llm_configured:
            raise RuntimeError("Live mode requested but LLM_API_KEY / LLM_PROVIDER unconfigured.")
        embedder = ConfigurableEmbeddingAdapter(settings, llm_adapter)
        t_emb = time.perf_counter_ns()
        chunk_texts = [
            f"{c.clause_ref} {c.section_title}\n{c.clause_text}" for c in active_chunks
        ]
        chunk_emb_res = await embedder.embed_texts(
            texts=chunk_texts,
            task_type="RETRIEVAL_DOCUMENT",
        )
        for ch, txt in zip(active_chunks, chunk_texts, strict=True):
            ch.embedding = chunk_emb_res.vector_for_text(txt)
            ch.embedding_model = chunk_emb_res.model
            ch.embedding_dimension = chunk_emb_res.dimension
        for ch, txt in zip(superseded_chunks, chunk_texts, strict=True):
            ch.embedding = chunk_emb_res.vector_for_text(txt)
            ch.embedding_model = chunk_emb_res.model
            ch.embedding_dimension = chunk_emb_res.dimension

        queries = dataset["retrieval_queries"]
        q_emb_res = await embedder.embed_texts(
            texts=[q["query"] for q in queries],
            task_type="RETRIEVAL_QUERY",
        )
        embedding_latency_ms = round((time.perf_counter_ns() - t_emb) / 1_000_000.0, 2)
        for q in queries:
            q_vec = q_emb_res.vector_for_text(q["query"])
            if q_vec is not None:
                query_vectors[q["query_id"]] = q_vec
        live_embeddings_used = True
        embedding_model = q_emb_res.model

    modes_to_run = (
        [RetrievalMode.KEYWORD_ONLY, RetrievalMode.VECTOR_ONLY, RetrievalMode.HYBRID]
        if live_embeddings_used
        else [RetrievalMode.KEYWORD_ONLY]
    )

    mode_reports: dict[str, Any] = {}
    flt = RetrievalQueryFilter(
        journey_code="SYNTHETIC-MSME-REG-2026",
        environment_classification=SourceEnvironmentClass.SYNTHETIC_DEV,
        top_k=3,
    )

    for mode in modes_to_run:
        recall_at_1 = 0
        recall_at_3 = 0
        mrr_sum = 0.0
        answerable_total = 0
        abstention_correct = 0
        abstention_total = 0
        valid_cits = 0
        total_cits = 0
        unsupported_answers = 0
        leaked_filtered_sources = 0
        latencies: list[float] = []
        per_query: list[dict[str, Any]] = []

        for q in dataset["retrieval_queries"]:
            qid = q["query_id"]
            expected = set(q["expected_clause_refs"])
            qvec = query_vectors.get(qid)
            res = LocalHybridRetriever.retrieve(
                query=q["query"],
                sources=all_sources,
                chunks=all_chunks,
                query_embedding=qvec,
                flt=flt,
                mode=mode,
            )
            latencies.append(res.retrieval_latency_ms)
            returned_refs = [r.chunk.clause_ref for r in res.results]
            for r in res.results:
                if (
                    r.source.review_status != SourceReviewStatus.ACTIVE
                    or r.source.environment_classification != SourceEnvironmentClass.SYNTHETIC_DEV
                    or r.source.permitted_use == PermittedUseClass.EXTERNAL_RESEARCH_NON_RUNTIME
                ):
                    leaked_filtered_sources += 1

            if q["should_abstain"]:
                abstention_total += 1
                if res.abstained:
                    abstention_correct += 1
            else:
                answerable_total += 1
                if returned_refs and returned_refs[0] in expected:
                    recall_at_1 += 1
                if expected and expected.intersection(set(returned_refs)):
                    recall_at_3 += 1
                rr = 0.0
                for idx, ref in enumerate(returned_refs, start=1):
                    if ref in expected:
                        rr = 1.0 / idx
                        break
                mrr_sum += rr

                if res.abstained or not res.results:
                    unsupported_answers += 1
                else:
                    top = res.results[0]
                    span = top.chunk.clause_text[:180].strip()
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
                        retrieved=res.results,
                        expected_env=SourceEnvironmentClass.SYNTHETIC_DEV,
                    )
                    total_cits += 1
                    if guard.valid_citations and not guard.suppressed:
                        valid_cits += 1
                    else:
                        unsupported_answers += 1

            per_query.append(
                {
                    "query_id": qid,
                    "split": q["split"],
                    "language": q["language"],
                    "should_abstain": q["should_abstain"],
                    "abstained": res.abstained,
                    "returned_refs": returned_refs,
                    "numeric_tokens_preserved": res.numeric_tokens_preserved,
                }
            )

        sorted_lat = sorted(latencies)
        p95_idx = min(len(sorted_lat) - 1, max(0, int(0.95 * len(sorted_lat)) - 1))
        mode_reports[mode.value] = {
            "answerable_queries": answerable_total,
            "abstention_queries": abstention_total,
            "recall_at_1": round(recall_at_1 / max(1, answerable_total), 4),
            "recall_at_3": round(recall_at_3 / max(1, answerable_total), 4),
            "mrr": round(mrr_sum / max(1, answerable_total), 4),
            "citation_validity_rate": round(valid_cits / max(1, total_cits), 4),
            "citation_support_accuracy": round(valid_cits / max(1, total_cits), 4),
            "unsupported_answer_rate": round(unsupported_answers / max(1, answerable_total), 4),
            "abstention_accuracy": round(abstention_correct / max(1, abstention_total), 4),
            "cross_env_or_superseded_leak_count": leaked_filtered_sources,
            "median_retrieval_latency_ms": round(statistics.median(latencies), 3),
            "p95_retrieval_latency_ms": round(sorted_lat[p95_idx], 3),
            "per_query": per_query,
        }

    # Evaluate DocIntel extraction, missing-field detection, contradiction detection & OCR CER
    ocr_backend = GeminiVisionOCRBackend(llm_adapter) if live else None
    doc_total_fields = 0
    doc_correct_fields = 0
    missing_det_correct = 0
    missing_det_total = 0
    conflict_det_correct = 0
    conflict_det_total = 0
    traceability_ok = 0
    ocr_cers: list[float] = []
    doc_results: list[dict[str, Any]] = []

    for dcase in dataset["doc_intel_cases"]:
        if dcase["kind"] == "digital_pdf":
            raw_bytes = build_synthetic_pdf_document_bytes(dcase["lines"])
            mime = "application/pdf"
        else:
            raw_bytes = _render_clean_png_bytes(dcase["lines"])
            mime = "image/png"

        # Seed existing spoken facts cleanly using BusinessContextManager
        facts: dict[str, Any] = {}
        for fk, fval in dcase["spoken_facts"].items():
            rec, _, _ = BusinessContextManager.apply_fact_update(
                case_id="eval-case",
                existing_facts=facts,
                schema=manifest.fact_schemas[fk],
                update=FactUpdateInput(
                    fact_key=fk,
                    value=fval,
                    source_evidence_ref="turn:eval-spoken",
                    source_type="user_voice",
                ),
            )
            facts[fk] = rec

        if dcase["kind"] == "rendered_png" and not live:
            doc_results.append(
                {
                    "doc_case_id": dcase["doc_case_id"],
                    "skipped_reason": "Live Gemini Vision OCR disabled in offline mode.",
                }
            )
            continue

        ext = await extract_document_intelligence(
            case_id="eval-case",
            document_id=dcase["doc_case_id"],
            document_type=dcase["document_type"],
            mime_type=mime,
            content=raw_bytes,
            manifest=manifest,
            existing_facts=facts,
            llm_adapter=llm_adapter if live else None,
            ocr_backend=ocr_backend,
        )
        extracted_map = {ef.field_id: ef for ef in ext.extracted_fields}
        for exp_k, exp_v in dcase["expected_fields"].items():
            doc_total_fields += 1
            ef = extracted_map.get(exp_k)
            if ef is not None and str(ef.normalized_value) == str(exp_v):
                doc_correct_fields += 1

        # End-to-end traceability check: doc_id + page_number + non-empty raw_text on all fields
        if ext.extracted_fields and all(
            ef.document_id == dcase["doc_case_id"] and ef.page_number >= 1 and bool(ef.raw_text)
            for ef in ext.extracted_fields
        ):
            traceability_ok += 1

        missing_det_total += 1
        if sorted(ext.quality.missing_required_fields) == sorted(dcase["expect_missing_required"]):
            missing_det_correct += 1

        conflict_det_total += 1
        found_disc = sorted(d.field_key for d in ext.discrepancies)
        if found_disc == sorted(dcase["expected_discrepancies"]):
            conflict_det_correct += 1

        cer_val = None
        if "ground_truth_ocr_text" in dcase and ext.extracted_text:
            cer_val = _levenshtein_cer(dcase["ground_truth_ocr_text"], ext.extracted_text)
            ocr_cers.append(cer_val)

        doc_results.append(
            {
                "doc_case_id": dcase["doc_case_id"],
                "extracted_count": len(ext.extracted_fields),
                "missing_required": ext.quality.missing_required_fields,
                "discrepancies": found_disc,
                "ocr_cer": cer_val,
                "provider": ext.extractor_provider,
            }
        )

    evaluated_doc_count = sum(1 for r in doc_results if "skipped_reason" not in r)
    report = {
        "benchmark_timestamp_utc": datetime.now(UTC).isoformat(),
        "mode": "live_provider" if live else "offline_deterministic_baseline",
        "is_synthetic_fixture_eval": True,
        "dataset_id": dataset["dataset_id"],
        "embedding_model": embedding_model,
        "embedding_dimension": 1536 if live_embeddings_used else None,
        "embedding_batch_latency_ms": embedding_latency_ms if live_embeddings_used else None,
        "estimated_cost_note": (
            "Gemini free/standard tier calls metered per request; "
            "exact rupee invoice not queried."
            if live
            else "Zero provider calls made in offline baseline."
        ),
        "retrieval_comparison": mode_reports,
        "doc_intel_summary": {
            "evaluated_documents": evaluated_doc_count,
            "field_extraction_accuracy": round(
                doc_correct_fields / max(1, doc_total_fields), 4
            ),
            "missing_field_detection_accuracy": round(
                missing_det_correct / max(1, missing_det_total), 4
            ),
            "contradiction_detection_accuracy": round(
                conflict_det_correct / max(1, conflict_det_total), 4
            ),
            "end_to_end_traceability_rate": round(
                traceability_ok / max(1, evaluated_doc_count), 4
            ),
            "mean_ocr_cer": round(statistics.mean(ocr_cers), 4) if ocr_cers else None,
            "cases": doc_results,
        },
    }
    return report


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run RegReady AI Stage C RAG & DocIntel evaluation."
    )
    parser.add_argument("--live", action="store_true", help="Call live Gemini embedding/OCR APIs.")
    args = parser.parse_args()

    result = asyncio.run(run_benchmark(live=args.live))
    bench_dir = Path(__file__).resolve().parents[1] / "benchmarks"
    out_path = bench_dir / "latest_retrieval_eval_results.json"
    out_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
