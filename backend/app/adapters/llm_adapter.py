"""Configurable LLM provider adapter (Google Gemini REST structured output)."""

from __future__ import annotations

import asyncio
import base64
import json
import time
from datetime import UTC, datetime
from typing import Any, Protocol

import httpx
from pydantic import BaseModel

from app.adapters.base import ProviderState, ServiceStatusItem
from app.core.config import Settings
from app.core.exceptions import (
    DomainValidationError,
    ExternalProviderError,
    ProviderUnconfiguredError,
)
from app.core.security import redact_secrets


class LLMExtractionResponse(BaseModel):
    """Structured LLM extraction metadata including real observed token usage."""

    raw_payload: dict[str, Any]
    provider: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int = 0
    latency_ms: int
    retry_count: int = 0
    provider_request_id: str | None = None


class LLMProvider(Protocol):
    """Interface for replaceable structured extraction and explanation LLM providers."""

    def get_status(self) -> ServiceStatusItem:
        """Report honest configuration readiness."""
        ...

    async def extract_structured(
        self, system_prompt: str, user_input: str, json_schema: dict[str, Any]
    ) -> LLMExtractionResponse:
        """Extract typed candidate facts without making regulatory eligibility decisions."""
        ...


class ConfigurableLLMAdapter:
    """Provider-agnostic LLM adapter backed by official Google Gemini REST structured outputs."""

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        retry_base_delay: float = 0.25,
    ):
        self._settings = settings
        self._transport = transport
        self._retry_base_delay = retry_base_delay
        self._last_state: ProviderState | None = None
        self._last_checked_at: datetime | None = None
        self._last_latency_ms: int | None = None
        self._last_error: str | None = None
        self._last_retry_count: int = 0

    def get_status(self) -> ServiceStatusItem:
        if not self._settings.is_llm_configured:
            return ServiceStatusItem(
                service_name="llm",
                provider=self._settings.llm_provider or "unconfigured",
                status=ProviderState.UNCONFIGURED,
                detail="LLM_PROVIDER, LLM_MODEL, or LLM_API_KEY is not set.",
                model=self._settings.llm_model or None,
                required_env_vars=["LLM_PROVIDER", "LLM_MODEL", "LLM_API_KEY"],
            )

        state = self._last_state or ProviderState.CONFIGURED
        detail = f"Model '{self._settings.llm_model}' configured."
        if state == ProviderState.FAILING and self._last_error:
            detail = f"Last LLM check failed: {self._last_error}"
        elif state == ProviderState.REACHABLE:
            detail = f"Model '{self._settings.llm_model}' verified reachable."

        return ServiceStatusItem(
            service_name="llm",
            provider=self._settings.llm_provider,
            status=state,
            detail=detail,
            model=self._settings.llm_model,
            last_checked_at=self._last_checked_at,
            last_latency_ms=self._last_latency_ms,
            required_env_vars=["LLM_PROVIDER", "LLM_MODEL", "LLM_API_KEY"],
        )

    def get_detailed_provider_status(self) -> ServiceStatusItem:
        """Distinguish unconfigured, configured_unverified, reachable, and failing explicitly."""
        base = self.get_status()
        if base.status == ProviderState.CONFIGURED and self._last_checked_at is None:
            return base.model_copy(
                update={
                    "status": ProviderState.CONFIGURED_UNVERIFIED,
                    "detail": (
                        f"Provider '{self._settings.llm_provider}' ({self._settings.llm_model}) "
                        "configured, not yet probed live."
                    ),
                }
            )
        return base

    def _gemini_base_url(self) -> str:
        if self._settings.llm_base_url.strip():
            return self._settings.llm_base_url.strip().rstrip("/")
        return "https://generativelanguage.googleapis.com"

    async def _post_gemini_with_retries(
        self,
        url: str,
        payload: dict[str, Any],
    ) -> tuple[dict[str, Any], int]:
        if not self._settings.is_llm_configured or self._settings.llm_api_key is None:
            raise ProviderUnconfiguredError("llm", "LLM_PROVIDER, LLM_MODEL, and LLM_API_KEY")

        if self._settings.llm_provider.strip().lower() != "gemini":
            raise DomainValidationError(
                f"Unsupported LLM_PROVIDER '{self._settings.llm_provider}'. "
                "Phase 3 supports 'gemini'."
            )

        headers = {
            "x-goog-api-key": self._settings.llm_api_key.get_secret_value(),
            "Content-Type": "application/json",
        }
        max_attempts = 1 + self._settings.llm_max_retries
        last_exc: Exception | None = None

        async with httpx.AsyncClient(
            timeout=self._settings.llm_timeout_seconds,
            transport=self._transport,
        ) as client:
            for attempt in range(max_attempts):
                started = time.perf_counter()
                try:
                    response = await client.post(url, headers=headers, json=payload)
                    latency_ms = int((time.perf_counter() - started) * 1000)

                    if response.status_code == 200:
                        self._last_state = ProviderState.REACHABLE
                        self._last_checked_at = datetime.now(UTC)
                        self._last_latency_ms = latency_ms
                        self._last_error = None
                        self._last_retry_count = attempt
                        try:
                            data = response.json()
                        except ValueError as exc:
                            raise ExternalProviderError(
                                "gemini", "Invalid JSON returned by Gemini API."
                            ) from exc
                        if not isinstance(data, dict):
                            raise ExternalProviderError(
                                "gemini", "Unexpected non-object Gemini API response."
                            )
                        return data, latency_ms

                    retry_after_raw = response.headers.get("Retry-After")
                    retry_after_sec: float | None = None
                    if retry_after_raw:
                        try:
                            retry_after_sec = max(0.0, min(120.0, float(retry_after_raw.strip())))
                        except ValueError:
                            retry_after_sec = None

                    if response.status_code in {429, 502, 503, 504} and attempt < max_attempts - 1:
                        wait_s = (
                            retry_after_sec
                            if retry_after_sec is not None
                            else self._retry_base_delay * (2**attempt)
                        )
                        await asyncio.sleep(wait_s)
                        continue

                    err_msg = redact_secrets(response.text[:240], self._settings)
                    self._last_state = ProviderState.FAILING
                    self._last_checked_at = datetime.now(UTC)
                    self._last_latency_ms = latency_ms
                    self._last_error = f"HTTP {response.status_code}"
                    if response.status_code == 429:
                        raise ExternalProviderError(
                            "gemini",
                            f"Rate limit exceeded (HTTP 429): {err_msg}",
                            status_code=429,
                            retryable=True,
                            retry_after_seconds=retry_after_sec,
                        )
                    raise ExternalProviderError(
                        "gemini",
                        f"HTTP {response.status_code}: {err_msg}",
                        status_code=502 if response.status_code >= 500 else response.status_code,
                        retryable=response.status_code >= 500,
                        retry_after_seconds=retry_after_sec,
                    )
                except asyncio.CancelledError:
                    raise
                except ExternalProviderError:
                    raise
                except httpx.TimeoutException as exc:
                    last_exc = exc
                    if attempt < max_attempts - 1:
                        await asyncio.sleep(self._retry_base_delay * (2**attempt))
                        continue
                    self._last_state = ProviderState.FAILING
                    self._last_checked_at = datetime.now(UTC)
                    self._last_error = "Request timed out"
                    raise ExternalProviderError(
                        "gemini",
                        "LLM request timed out.",
                        status_code=504,
                        retryable=True,
                    ) from exc
                except httpx.HTTPError as exc:
                    last_exc = exc
                    if attempt < max_attempts - 1:
                        await asyncio.sleep(self._retry_base_delay * (2**attempt))
                        continue
                    self._last_state = ProviderState.FAILING
                    self._last_checked_at = datetime.now(UTC)
                    self._last_error = type(exc).__name__
                    raise ExternalProviderError(
                        "gemini",
                        f"Transport error ({type(exc).__name__}).",
                        status_code=502,
                        retryable=True,
                    ) from exc

        raise ExternalProviderError(
            "gemini",
            f"Exhausted retries: {type(last_exc).__name__ if last_exc else 'unknown'}",
            status_code=502,
        )

    async def extract_structured(
        self,
        system_prompt: str,
        user_input: str,
        json_schema: dict[str, Any],
    ) -> LLMExtractionResponse:
        if not self._settings.is_llm_configured:
            raise ProviderUnconfiguredError("llm", "LLM_PROVIDER, LLM_MODEL, and LLM_API_KEY")

        model = self._settings.llm_model.strip()
        url = f"{self._gemini_base_url()}/v1beta/models/{model}:generateContent"
        request_body = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_input}]}],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseJsonSchema": json_schema,
                "temperature": 0.0,
            },
        }

        data, latency_ms = await self._post_gemini_with_retries(url, request_body)
        candidates = data.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            raise ExternalProviderError("gemini", "Response contained zero candidates.")

        parts = candidates[0].get("content", {}).get("parts", [])
        raw_text = "".join(
            str(p.get("text", "")) for p in parts if isinstance(p, dict) and "text" in p
        ).strip()
        if not raw_text:
            raise ExternalProviderError("gemini", "Response candidate contained empty text.")

        try:
            parsed = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            raise ExternalProviderError(
                "gemini", "Structured JSON response was malformed."
            ) from exc

        if not isinstance(parsed, dict):
            raise ExternalProviderError("gemini", "Structured JSON root must be an object.")

        usage = data.get("usageMetadata", {})
        prompt_tokens = int(usage.get("promptTokenCount", 0) or 0)
        completion_tokens = int(usage.get("candidatesTokenCount", 0) or 0)
        total_tokens = int(usage.get("totalTokenCount", prompt_tokens + completion_tokens) or 0)

        return LLMExtractionResponse(
            raw_payload=parsed,
            provider=self._settings.llm_provider,
            model=str(data.get("modelVersion") or model),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            latency_ms=latency_ms,
            retry_count=self._last_retry_count,
            provider_request_id=data.get("responseId"),
        )

    async def extract_vision_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        image_bytes: bytes,
        image_mime_type: str,
        json_schema: dict[str, Any],
    ) -> LLMExtractionResponse:
        """Run Gemini multimodal structured extraction over an image/scanned page."""
        if not self._settings.is_llm_configured:
            raise ProviderUnconfiguredError("llm", "LLM_PROVIDER, LLM_MODEL, and LLM_API_KEY")

        model = self._settings.llm_model.strip()
        url = f"{self._gemini_base_url()}/v1beta/models/{model}:generateContent"
        encoded_img = base64.b64encode(image_bytes).decode("ascii")
        request_body = {
            "systemInstruction": {"parts": [{"text": system_prompt}]},
            "contents": [
                {
                    "role": "user",
                    "parts": [
                        {"text": user_prompt},
                        {"inlineData": {"mimeType": image_mime_type, "data": encoded_img}},
                    ],
                }
            ],
            "generationConfig": {
                "responseMimeType": "application/json",
                "responseJsonSchema": json_schema,
                "temperature": 0.0,
            },
        }
        data, latency_ms = await self._post_gemini_with_retries(url, request_body)
        candidates = data.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            raise ExternalProviderError("gemini", "Vision response contained zero candidates.")

        parts = candidates[0].get("content", {}).get("parts", [])
        raw_text = "".join(
            str(p.get("text", "")) for p in parts if isinstance(p, dict) and "text" in p
        ).strip()
        if not raw_text:
            raise ExternalProviderError("gemini", "Vision response contained empty text.")
        try:
            parsed = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            raise ExternalProviderError(
                "gemini", "Vision structured JSON response was malformed."
            ) from exc
        if not isinstance(parsed, dict):
            raise ExternalProviderError("gemini", "Vision JSON root must be an object.")

        usage = data.get("usageMetadata", {})
        p_tok = int(usage.get("promptTokenCount", 0) or 0)
        c_tok = int(usage.get("candidatesTokenCount", 0) or 0)
        t_tok = int(usage.get("totalTokenCount", p_tok + c_tok) or 0)
        return LLMExtractionResponse(
            raw_payload=parsed,
            provider=self._settings.llm_provider,
            model=str(data.get("modelVersion") or model),
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            total_tokens=t_tok,
            latency_ms=latency_ms,
            retry_count=self._last_retry_count,
            provider_request_id=data.get("responseId"),
        )

    async def embed_contents(
        self,
        *,
        texts: list[str],
        task_type: str = "RETRIEVAL_DOCUMENT",
        model_override: str | None = None,
        output_dimensionality: int = 1536,
    ) -> tuple[list[list[float]], str, int, int]:
        """Generate real dense embeddings via Gemini :batchEmbedContents REST API."""
        if not texts:
            return [], (model_override or self._settings.llm_embedding_model), 0, 0
        if not self._settings.is_llm_configured:
            raise ProviderUnconfiguredError("llm", "LLM_PROVIDER, LLM_MODEL, and LLM_API_KEY")

        model = (model_override or self._settings.llm_embedding_model).strip()
        url = f"{self._gemini_base_url()}/v1beta/models/{model}:batchEmbedContents"
        requests_payload = [
            {
                "model": f"models/{model}",
                "content": {"parts": [{"text": txt}]},
                "taskType": task_type,
                "outputDimensionality": output_dimensionality,
            }
            for txt in texts
        ]
        data, latency_ms = await self._post_gemini_with_retries(
            url,
            {"requests": requests_payload},
        )
        raw_embeddings = data.get("embeddings")
        if not isinstance(raw_embeddings, list) or len(raw_embeddings) != len(texts):
            raise ExternalProviderError(
                "gemini",
                "Embedding API returned mismatched vector count.",
            )
        vectors: list[list[float]] = []
        for item in raw_embeddings:
            vals = item.get("values") if isinstance(item, dict) else None
            if not isinstance(vals, list):
                raise ExternalProviderError("gemini", "Embedding vector missing 'values'.")
            vectors.append([float(v) for v in vals])
        # Gemini batchEmbedContents does not always include token metadata; compute fallback 0
        return vectors, model, 0, latency_ms

    async def probe_health(self) -> ServiceStatusItem:
        """Verify Gemini model endpoint reachability via lightweight GET metadata request."""
        if not self._settings.is_llm_configured or self._settings.llm_api_key is None:
            return self.get_detailed_provider_status()

        model = self._settings.llm_model.strip()
        url = f"{self._gemini_base_url()}/v1beta/models/{model}"
        started = time.perf_counter()
        try:
            async with httpx.AsyncClient(
                timeout=min(self._settings.llm_timeout_seconds, 10.0),
                transport=self._transport,
            ) as client:
                resp = await client.get(
                    url,
                    headers={"x-goog-api-key": self._settings.llm_api_key.get_secret_value()},
                )
            latency_ms = int((time.perf_counter() - started) * 1000)
            self._last_checked_at = datetime.now(UTC)
            self._last_latency_ms = latency_ms
            if resp.status_code == 200:
                self._last_state = ProviderState.REACHABLE
                self._last_error = None
            else:
                self._last_state = ProviderState.FAILING
                self._last_error = f"HTTP {resp.status_code}"
        except Exception as exc:
            self._last_checked_at = datetime.now(UTC)
            self._last_state = ProviderState.FAILING
            self._last_error = type(exc).__name__

        return self.get_detailed_provider_status()
