"""Hybrid RAG retrieval: PostgreSQL FTS + pgvector cosine + metadata filters + RRF + abstention."""

from __future__ import annotations

import math
import re
import time
from datetime import date
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from app.modules.knowledge_engine.embeddings import EXPECTED_PGVECTOR_DIMENSION
from app.modules.knowledge_engine.source_vault import (
    PermittedUseClass,
    RegulatorySourceRecord,
    SourceClauseChunk,
    SourceEnvironmentClass,
    SourceReviewStatus,
)

# Deterministic EN/HI/KN legal keyword crosswalk preserving original query & numbers intact
_MULTILINGUAL_TERM_CROSSWALK: tuple[tuple[str, str], ...] = (
    ("ವಹಿವಾಟು", "turnover"),
    ("ಲಕ್ಷ", "lakh"),
    ("ಕೋಟಿ", "crore"),
    ("ಉದ್ಯೋಗಿಗಳು", "employees"),
    ("ನೌಕರರು", "employees"),
    ("ಪರಂಪರೆ", "heritage zone"),
    ("ಪಾರಂಪರಿಕ", "heritage zone"),
    ("ರಾಸಾಯನಿಕ", "hazardous solvents"),
    ("ಅಪಾಯಕಾರಿ", "hazardous solvents"),
    ("ಬಾಡಿಗೆ", "leased premises"),
    ("ಪಟ್ಟಾ", "leased premises"),
    ("ಸ್ವಂತ", "owned premises"),
    ("ತಯಾರಿಕೆ", "manufacturing"),
    ("ತಯಾರಿಕಾ", "manufacturing"),
    ("ಸೇವಾ", "service"),
    ("ವ್ಯಾಪಾರ", "trading"),
    ("ದ್ರಾವಕ", "solvents"),
    ("ಸುರಕ್ಷತಾ", "safety plan"),
    ("ಭೂಮಾಲೀಕರ", "landowner noc"),
    ("टर्नओवर", "turnover"),
    ("कारोबार", "turnover"),
    ("लाख", "lakh"),
    ("करोड़", "crore"),
    ("कर्मचारी", "employees"),
    ("कर्मचारियों", "employees"),
    ("विरासत", "heritage zone"),
    ("परंपरा", "heritage zone"),
    ("निषिद्ध", "prohibited"),
    ("खतरनाक", "hazardous solvents"),
    ("रासायनिक", "hazardous solvents"),
    ("सॉल्वेंट", "solvents"),
    ("सुरक्षा", "safety plan"),
    ("किराए", "leased premises"),
    ("किराये", "leased premises"),
    ("मकान", "landowner"),
    ("स्वामित्व", "owned"),
    ("पट्टा", "leased premises"),
    ("उत्पादन", "manufacturing"),
    ("विनिर्माण", "manufacturing"),
    ("व्यापार", "trading"),
)
_DIGIT_TOKEN_RE = re.compile(r"\d+(?:[.,]\d+)?")

# Stopwords and generic statutory scaffolding filtered out before meaningful lexical scoring
_GENERIC_STOPWORDS: frozenset[str] = frozenset(
    {
        "the",
        "and",
        "for",
        "are",
        "when",
        "does",
        "what",
        "how",
        "why",
        "where",
        "which",
        "with",
        "into",
        "from",
        "that",
        "this",
        "they",
        "their",
        "only",
        "also",
        "should",
        "must",
        "need",
        "under",
        "about",
        "section",
        "clause",
        "rule",
        "rules",
        "act",
        "procedure",
        "policy",
        "requirement",
        "requirements",
        "eligible",
        "eligibility",
        "required",
        "require",
        "requires",
        "unit",
        "units",
        "synthetic",
        "filing",
        "registration",
        "apply",
        "applies",
        "क्या",
        "है",
        "हैं",
        "के",
        "लिए",
        "में",
        "और",
        "का",
        "की",
        "नियम",
        "प्रक्रिया",
        "अनिवार्य",
        "अंतिम",
        "ತಿಳಿಸಿ",
        "ಏನು",
        "ಯಾವ",
        "ನಿಯಮ",
        "ಇದ್ದರೆ",
        "ಅನ್ವಯವಾಗುತ್ತದೆ",
    }
)

# Explicit out-of-scope domain markers unrelated to SYNTHETIC-MSME-REG-2026 fixture clauses
_OUT_OF_SCOPE_MARKERS: frozenset[str] = frozenset(
    {
        "igst",
        "cgst",
        "sgst",
        "gst",
        "fema",
        "odi",
        "lut",
        "rbi",
        "sebi",
        "customs",
        "exporter",
        "exporters",
        "export",
        "trademark",
        "patent",
        "copyright",
        "epfo",
        "esic",
        "fssai",
        "tds",
        "roc",
        "din",
        "llpin",
        "bankruptcy",
        "ibc",
        "nclt",
        "विदेशी",
        "मुद्रा",
        "पेटेंट",
        "कॉपीराइट",
        "निधि",
        "ಪೇಟೆಂಟ್",
        "ಟ್ರೇಡ್",
        "ಮಾಲಿನ್ಯ",
        "spcb",
        "dgft",
        "gstr",
        "gstr-3b",
        "dir-3",
        "80-iac",
    }
)


class RetrievalMode(StrEnum):
    """Comparable retrieval configurations for Phase 4/7 ablation evaluation."""

    HYBRID = "hybrid"
    KEYWORD_ONLY = "keyword_only"
    VECTOR_ONLY = "vector_only"


class RetrievalQueryFilter(BaseModel):
    """Mandatory SourceVault eligibility constraints enforced before scoring."""

    journey_code: str = "SYNTHETIC-MSME-REG-2026"
    environment_classification: SourceEnvironmentClass = SourceEnvironmentClass.SYNTHETIC_DEV
    jurisdiction: str | None = "India"
    reference_date: date | None = Field(default_factory=date.today)
    required_source_version: str | None = None
    top_k: int = Field(default=5, ge=1, le=20)
    min_vector_similarity: float = 0.62
    min_keyword_score: float = 0.38
    min_meaningful_coverage: float = 0.18
    min_hybrid_vector_floor: float = 0.48
    bypass_abstention_gate: bool = False


class RetrievedClauseItem(BaseModel):
    """Single ranked regulatory passage returned by Keyword, Vector, or Hybrid RRF."""

    chunk: SourceClauseChunk
    source: RegulatorySourceRecord
    keyword_score: float = 0.0
    vector_score: float = 0.0
    fused_score: float = 0.0
    rank: int = Field(ge=1)
    retrieval_method: str


class RetrievalResponse(BaseModel):
    """Complete hybrid retrieval output including multilingual query trace and abstention."""

    query_original: str
    query_normalized: str
    numeric_tokens_preserved: bool = True
    mode: RetrievalMode
    results: list[RetrievedClauseItem] = Field(default_factory=list)
    abstained: bool = False
    abstention_reason: str | None = None
    filtered_out_count: int = 0
    candidate_pool_size: int = 0
    retrieval_latency_ms: float = 0.0


def prepare_multilingual_query(query: str) -> tuple[str, str, bool]:
    """Preserve original Kannada/Hindi/English query while appending legal term glosses.

    Never mutates numbers or statutory thresholds; asserts exact digit sequence preservation.
    """
    orig = query.strip()
    orig_nums = _DIGIT_TOKEN_RE.findall(orig)
    additions: list[str] = []
    for native_term, eng_gloss in _MULTILINGUAL_TERM_CROSSWALK:
        if native_term in orig and eng_gloss not in orig.lower():
            additions.append(eng_gloss)
    normalized = f"{orig} {' '.join(additions)}".strip() if additions else orig
    norm_nums = _DIGIT_TOKEN_RE.findall(normalized)
    return orig, normalized, (orig_nums == norm_nums)


def is_eligible_source(
    source: RegulatorySourceRecord,
    flt: RetrievalQueryFilter,
) -> bool:
    """Enforce active status, permitted-use, environment isolation, and effective date."""
    if source.review_status != SourceReviewStatus.ACTIVE:
        return False
    if source.permitted_use == PermittedUseClass.EXTERNAL_RESEARCH_NON_RUNTIME:
        return False
    if source.environment_classification != flt.environment_classification:
        return False
    if source.journey_code != flt.journey_code:
        return False
    if flt.jurisdiction and source.jurisdiction.lower() not in {"india", flt.jurisdiction.lower()}:
        return False
    if flt.required_source_version and source.version_label != flt.required_source_version:
        return False
    if flt.reference_date and source.effective_date and source.effective_date > flt.reference_date:
        return False
    return True


def _tokenize_for_fts(text: str) -> list[str]:
    return [
        tok
        for tok in re.findall(r"[A-Za-z0-9_.-]+|[\u0900-\u097f]+|[\u0c80-\u0cff]+", text.lower())
        if len(tok) >= 2 or tok.isdigit()
    ]


def _cosine_similarity(vec_a: list[float] | None, vec_b: list[float] | None) -> float:
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot = sum(a * b for a, b in zip(vec_a, vec_b, strict=True))
    na = math.sqrt(sum(a * a for a in vec_a))
    nb = math.sqrt(sum(b * b for b in vec_b))
    if na <= 1e-9 or nb <= 1e-9:
        return 0.0
    return max(0.0, min(1.0, dot / (na * nb)))


class LocalHybridRetriever:
    """Deterministic BM25/FTS + dense cosine + RRF (k=60) retriever matching PostgreSQL logic."""

    RRF_K = 60

    @classmethod
    def retrieve(
        cls,
        *,
        query: str,
        sources: list[RegulatorySourceRecord],
        chunks: list[SourceClauseChunk],
        query_embedding: list[float] | None = None,
        flt: RetrievalQueryFilter | None = None,
        mode: RetrievalMode = RetrievalMode.HYBRID,
    ) -> RetrievalResponse:
        flt = flt or RetrievalQueryFilter()
        started_ns = time.perf_counter_ns()
        orig_q, norm_q, nums_preserved = prepare_multilingual_query(query)
        source_by_id = {s.source_id: s for s in sources}

        eligible_pairs: list[tuple[SourceClauseChunk, RegulatorySourceRecord]] = []
        filtered_out = 0
        for ch in chunks:
            src = source_by_id.get(ch.source_id)
            if src is None or not is_eligible_source(src, flt):
                filtered_out += 1
                continue
            if (
                query_embedding is not None
                and ch.embedding is not None
                and (
                    len(ch.embedding) != len(query_embedding)
                    or len(ch.embedding) != EXPECTED_PGVECTOR_DIMENSION
                )
            ):
                filtered_out += 1
                continue
            eligible_pairs.append((ch, src))

        if not eligible_pairs:
            return RetrievalResponse(
                query_original=orig_q,
                query_normalized=norm_q,
                numeric_tokens_preserved=nums_preserved,
                mode=mode,
                results=[],
                abstained=True,
                abstention_reason=(
                    "No active permitted regulatory clauses match environment and filters."
                ),
                filtered_out_count=filtered_out,
                candidate_pool_size=0,
                retrieval_latency_ms=round((time.perf_counter_ns() - started_ns) / 1_000_000.0, 3),
            )

        raw_q_tokens = _tokenize_for_fts(norm_q)
        meaningful_q_tokens = [t for t in raw_q_tokens if t not in _GENERIC_STOPWORDS]
        q_set = set(meaningful_q_tokens) if meaningful_q_tokens else set(raw_q_tokens)

        # Detect out-of-scope statutory regimes absent from the active corpus
        corpus_all_tokens: set[str] = set()
        df: dict[str, int] = {}
        doc_tokens: dict[str, list[str]] = {}
        for ch, _ in eligible_pairs:
            toks = [
                t
                for t in _tokenize_for_fts(f"{ch.clause_ref} {ch.section_title} {ch.clause_text}")
                if t not in _GENERIC_STOPWORDS
            ]
            doc_tokens[ch.clause_id] = toks
            tok_set = set(toks)
            corpus_all_tokens.update(tok_set)
            for t in tok_set:
                df[t] = df.get(t, 0) + 1

        raw_lower_tokens = set(_tokenize_for_fts(orig_q))
        oos_hits = {t for t in raw_lower_tokens if t in _OUT_OF_SCOPE_MARKERS} - corpus_all_tokens

        n_docs = len(eligible_pairs)
        avg_dl = sum(len(v) for v in doc_tokens.values()) / max(1, n_docs)

        scored: list[dict[str, Any]] = []
        for ch, src in eligible_pairs:
            toks = doc_tokens[ch.clause_id]
            dl = max(1, len(toks))
            kw_score = 0.0
            matched_q = 0
            for q_tok in q_set:
                tf = sum(1 for t in toks if t == q_tok)
                if tf > 0:
                    matched_q += 1
                    doc_freq = df.get(q_tok, 0)
                    idf = math.log(1.0 + (n_docs - doc_freq + 0.5) / (doc_freq + 0.5))
                    norm_len = 0.25 + 0.75 * dl / max(1.0, avg_dl)
                    kw_score += idf * (tf * 2.2) / (tf + 1.2 * norm_len)
            exact_clause_hit = bool(q_set and ch.clause_ref.lower() in norm_q.lower())
            if exact_clause_hit:
                kw_score += 2.0
                matched_q = max(matched_q, len(q_set))
            coverage = matched_q / max(1, len(q_set))
            # Normalize keyword score softly into [0, 1+) scale for threshold readability
            norm_kw = kw_score / (kw_score + 1.5) if kw_score > 0 else 0.0

            vec_score = _cosine_similarity(query_embedding, ch.embedding)
            scored.append(
                {
                    "chunk": ch,
                    "source": src,
                    "kw": norm_kw,
                    "vec": vec_score,
                    "coverage": coverage,
                    "exact_clause_hit": exact_clause_hit,
                }
            )

        # Compute independent rankings for RRF
        kw_ranked = sorted(
            [s for s in scored if s["kw"] > 0],
            key=lambda x: (-x["kw"], x["chunk"].clause_ref),
        )
        vec_ranked = sorted(
            [s for s in scored if s["vec"] > 0],
            key=lambda x: (-x["vec"], x["chunk"].clause_ref),
        )
        kw_rank_map = {item["chunk"].clause_id: idx + 1 for idx, item in enumerate(kw_ranked)}
        vec_rank_map = {item["chunk"].clause_id: idx + 1 for idx, item in enumerate(vec_ranked)}

        ranked_items: list[dict[str, Any]] = []
        for item in scored:
            cid = item["chunk"].clause_id
            kw_s = float(item["kw"])
            vec_s = float(item["vec"])
            if mode == RetrievalMode.KEYWORD_ONLY:
                if kw_s <= 0:
                    continue
                fused = kw_s
            elif mode == RetrievalMode.VECTOR_ONLY:
                if vec_s <= 0:
                    continue
                fused = vec_s
            else:
                if kw_s <= 0 and vec_s <= 0:
                    continue
                rrf = 0.0
                if cid in kw_rank_map:
                    rrf += 1.0 / (cls.RRF_K + kw_rank_map[cid])
                if cid in vec_rank_map:
                    rrf += 1.0 / (cls.RRF_K + vec_rank_map[cid])
                # Slight precision bonus when lexical + vector signals both agree
                both_hit = vec_s >= flt.min_vector_similarity and kw_s > 0
                fused = rrf + (0.005 * kw_s if both_hit else 0.0)
            ranked_items.append({**item, "fused": fused})

        ranked_items.sort(key=lambda x: (-x["fused"], -x["vec"], -x["kw"]))
        top_items = ranked_items[: flt.top_k]

        # Calibrated relevance & answerability abstention gate
        max_kw = max((x["kw"] for x in top_items), default=0.0)
        max_vec = max((x["vec"] for x in top_items), default=0.0)
        max_cov = max((x["coverage"] for x in top_items), default=0.0)
        has_exact_clause = any(bool(x["exact_clause_hit"]) for x in top_items)
        cov_ok = (max_cov >= flt.min_meaningful_coverage) or len(q_set) <= 2 or has_exact_clause

        sufficient = False
        if mode == RetrievalMode.KEYWORD_ONLY:
            sufficient = (not oos_hits or has_exact_clause) and (
                (max_kw >= flt.min_keyword_score and cov_ok) or has_exact_clause
            )
        elif mode == RetrievalMode.VECTOR_ONLY:
            sufficient = (not oos_hits or max_vec >= 0.72) and (
                max_vec >= flt.min_vector_similarity
            )
        else:
            vec_available = query_embedding is not None and any(
                ch.embedding is not None for ch, _ in eligible_pairs
            )
            if oos_hits and not has_exact_clause:
                sufficient = False
            elif vec_available:
                # Joint answerability: high semantic similarity or lexical + vector floor
                sufficient = (max_vec >= flt.min_vector_similarity) or (
                    max_kw >= flt.min_keyword_score
                    and cov_ok
                    and max_vec >= flt.min_hybrid_vector_floor
                )
            else:
                sufficient = (max_kw >= flt.min_keyword_score and cov_ok) or has_exact_clause

        elapsed_ms = round((time.perf_counter_ns() - started_ns) / 1_000_000.0, 3)
        if not flt.bypass_abstention_gate and (not sufficient or not top_items):
            reason = (
                f"Out-of-scope statutory terms detected ({', '.join(sorted(oos_hits))}); "
                "system abstained rather than extrapolating unsupported requirements."
                if oos_hits
                else "No retrieved clause cleared minimum lexical, coverage, or vector similarity "
                "support; system abstained rather than extrapolating unsupported requirements."
            )
            return RetrievalResponse(
                query_original=orig_q,
                query_normalized=norm_q,
                numeric_tokens_preserved=nums_preserved,
                mode=mode,
                results=[],
                abstained=True,
                abstention_reason=reason,
                filtered_out_count=filtered_out,
                candidate_pool_size=len(eligible_pairs),
                retrieval_latency_ms=elapsed_ms,
            )

        results = [
            RetrievedClauseItem(
                chunk=it["chunk"],
                source=it["source"],
                keyword_score=round(float(it["kw"]), 4),
                vector_score=round(float(it["vec"]), 4),
                fused_score=round(float(it["fused"]), 6),
                rank=idx + 1,
                retrieval_method=mode.value,
            )
            for idx, it in enumerate(top_items)
        ]
        return RetrievalResponse(
            query_original=orig_q,
            query_normalized=norm_q,
            numeric_tokens_preserved=nums_preserved,
            mode=mode,
            results=results,
            abstained=False,
            filtered_out_count=filtered_out,
            candidate_pool_size=len(eligible_pairs),
            retrieval_latency_ms=elapsed_ms,
        )


def build_pgvector_hybrid_sql(
    *,
    journey_code: str,
    environment_classification: str,
    query_text: str,
    query_vector_literal: str | None,
    top_k: int = 5,
) -> tuple[str, tuple[Any, ...]]:
    """Return parameterized PostgreSQL hybrid FTS + pgvector RRF SQL for runtime DB mode."""
    sql = """
    WITH filtered AS (
        SELECT
            sc.id,
            sc.source_id,
            sc.clause_ref,
            sc.section_title,
            sc.clause_text,
            sc.page_number,
            sc.clause_hash,
            rs.source_code,
            rs.version_label,
            GREATEST(
                ts_rank_cd(sc.search_tsv, websearch_to_tsquery('english', %s)),
                ts_rank_cd(sc.search_tsv_simple, websearch_to_tsquery('simple', %s))
            ) AS kw_score,
            CASE
                WHEN %s::vector(1536) IS NOT NULL AND sc.embedding IS NOT NULL
                THEN 1.0 - (sc.embedding <=> %s::vector(1536))
                ELSE 0.0
            END AS vec_score
        FROM public.source_clauses sc
        JOIN public.regulatory_sources rs ON rs.id = sc.source_id
        WHERE rs.review_status = 'active'
          AND rs.permitted_use <> 'external_research_non_runtime'
          AND rs.journey_code = %s
          AND rs.environment_classification = %s
          AND (rs.effective_date IS NULL OR rs.effective_date <= CURRENT_DATE)
    ),
    ranked AS (
        SELECT *,
            ROW_NUMBER() OVER (ORDER BY kw_score DESC, clause_ref) AS kw_rank,
            ROW_NUMBER() OVER (ORDER BY vec_score DESC, clause_ref) AS vec_rank
        FROM filtered
        WHERE kw_score > 0 OR vec_score > 0.62
    )
    SELECT *,
        (CASE WHEN kw_score > 0 THEN 1.0 / (60 + kw_rank) ELSE 0.0 END)
        + (CASE WHEN vec_score > 0.62 THEN 1.0 / (60 + vec_rank) ELSE 0.0 END) AS rrf_score
    FROM ranked
    ORDER BY rrf_score DESC, vec_score DESC
    LIMIT %s
    """
    params = (
        query_text,
        query_text,
        query_vector_literal,
        query_vector_literal,
        journey_code,
        environment_classification,
        top_k,
    )
    return sql, params
