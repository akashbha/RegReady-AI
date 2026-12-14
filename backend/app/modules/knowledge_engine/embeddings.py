"""Configurable multilingual embedding adapter enforcing verified 1536-dim vectors."""

from __future__ import annotations

import hashlib
import math
from typing import Protocol

from pydantic import BaseModel, Field

from app.adapters.llm_adapter import ConfigurableLLMAdapter
from app.core.config import Settings
from app.core.exceptions import DomainValidationError

EXPECTED_PGVECTOR_DIMENSION = 1536


class EmbeddingBatchResult(BaseModel):
    """Real embedding batch telemetry including model, dimension & dedupe metrics."""

    embeddings_by_hash: dict[str, list[float]] = Field(default_factory=dict)
    model: str
    model_version: str
    dimension: int = EXPECTED_PGVECTOR_DIMENSION
    api_calls: int = 0
    embedded_count: int = 0
    skipped_duplicate_count: int = 0
    tokens_used: int = 0
    latency_ms: int = 0

    def vector_for_text(self, text: str) -> list[float] | None:
        """Lookup verified vector using exact UTF-8 SHA-256 hash of input text."""
        h = hashlib.sha256(text.encode("utf-8")).hexdigest()
        return self.embeddings_by_hash.get(h)


def validate_embedding_vector(vector: list[float], *, expected_dim: int) -> list[float]:
    """Validate finite length == expected_dim without ever padding or truncating."""
    if len(vector) != expected_dim:
        raise DomainValidationError(
            f"Incompatible embedding vector dimension: got {len(vector)}, "
            f"expected {expected_dim}. Refusing to pad or truncate vectors silently.",
            code="embedding_dimension_mismatch",
        )
    if not all(math.isfinite(float(v)) for v in vector):
        raise DomainValidationError(
            "Embedding vector contains non-finite NaN or Inf entries.",
            code="invalid_embedding_values",
        )
    norm = math.sqrt(sum(float(v) * float(v) for v in vector))
    if norm <= 1e-9:
        raise DomainValidationError(
            "Embedding provider returned a zero-norm vector.",
            code="zero_norm_embedding",
        )
    # Gemini gemini-embedding-2 returns L2 norm == 1.0 natively at 1536;
    # normalize sub-vectors cleanly if a model outputs unnormalized MRL components.
    if abs(norm - 1.0) > 1e-3:
        return [float(v) / norm for v in vector]
    return [float(v) for v in vector]


class EmbeddingProvider(Protocol):
    """Protocol abstracting dense embedding generation & query embedding."""

    async def embed_texts(
        self,
        texts: list[str],
        *,
        task_type: str = "RETRIEVAL_DOCUMENT",
        existing_vectors_by_hash: dict[str, list[float]] | None = None,
    ) -> EmbeddingBatchResult:
        """Return verified normalized vectors keyed by SHA-256 text hash."""
        ...


class ConfigurableEmbeddingAdapter:
    """Gemini REST embedding adapter using verified MRL outputDimensionality=1536."""

    def __init__(self, settings: Settings, llm_adapter: ConfigurableLLMAdapter):
        self._settings = settings
        self._llm = llm_adapter
        self._expected_dim = settings.llm_embedding_dimension
        if self._expected_dim != EXPECTED_PGVECTOR_DIMENSION:
            raise DomainValidationError(
                f"Configured llm_embedding_dimension={self._expected_dim} does not match "
                f"PostgreSQL schema vector({EXPECTED_PGVECTOR_DIMENSION}).",
                code="incompatible_embedding_space",
            )

    async def embed_texts(
        self,
        texts: list[str],
        *,
        task_type: str = "RETRIEVAL_DOCUMENT",
        existing_vectors_by_hash: dict[str, list[float]] | None = None,
        batch_size: int = 16,
    ) -> EmbeddingBatchResult:
        existing = existing_vectors_by_hash or {}
        model_name = self._settings.llm_embedding_model.strip() or "gemini-embedding-2"
        out_map: dict[str, list[float]] = {}
        pending_pairs: list[tuple[str, str]] = []
        skipped = 0

        seen_in_batch: set[str] = set()
        for raw_text in texts:
            text_hash = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()
            if text_hash in existing:
                vec = validate_embedding_vector(
                    existing[text_hash],
                    expected_dim=self._expected_dim,
                )
                out_map[text_hash] = vec
                skipped += 1
            elif text_hash not in seen_in_batch:
                seen_in_batch.add(text_hash)
                pending_pairs.append((text_hash, raw_text))
            else:
                skipped += 1

        api_calls = 0
        total_latency_ms = 0
        total_tokens = 0
        embedded_count = 0

        for start in range(0, len(pending_pairs), max(1, batch_size)):
            chunk = pending_pairs[start : start + max(1, batch_size)]
            vectors, used_model, tok_count, lat_ms = await self._llm.embed_contents(
                texts=[pair[1] for pair in chunk],
                task_type=task_type,
                model_override=model_name,
                output_dimensionality=self._expected_dim,
            )
            model_name = used_model
            api_calls += 1
            total_latency_ms += lat_ms
            total_tokens += tok_count
            for (h_key, _), raw_vec in zip(chunk, vectors, strict=True):
                validated = validate_embedding_vector(
                    raw_vec,
                    expected_dim=self._expected_dim,
                )
                out_map[h_key] = validated
                embedded_count += 1

        return EmbeddingBatchResult(
            embeddings_by_hash=out_map,
            model=model_name,
            model_version="v1beta",
            dimension=self._expected_dim,
            api_calls=api_calls,
            embedded_count=embedded_count,
            skipped_duplicate_count=skipped,
            tokens_used=total_tokens,
            latency_ms=total_latency_ms,
        )
