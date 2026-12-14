"""Replaceable speech provider adapter for Sarvam AI Saaras v4 STT & Bulbul v4 Flash TTS."""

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

BULBUL_V4_SPEAKERS_BY_LANG: dict[str, tuple[str, ...]] = {
    "en-IN": ("simran_en_customer", "shubh_enhi_ads"),
    "hi-IN": ("kavya_hi_conversational", "ritu_hi_customer", "ishita_hi_devotional"),
    "kn-IN": ("shubh_enhi_ads", "simran_en_customer"),
}
BULBUL_V3_SPEAKERS: frozenset[str] = frozenset({"shubh", "ritu", "simran", "priya", "kavya"})
VALID_STT_MODES: frozenset[str] = frozenset(
    {"transcribe", "translate", "verbatim", "translit", "codemix"}
)
VALID_SARVAM_LANGUAGES: frozenset[str] = frozenset(
    {
        "unknown",
        "en-IN",
        "hi-IN",
        "kn-IN",
        "ta-IN",
        "te-IN",
        "bn-IN",
        "mr-IN",
        "gu-IN",
        "ml-IN",
        "pa-IN",
        "od-IN",
    }
)


class TranscriptionResult(BaseModel):
    """Normalized STT output contract matching Sarvam /speech-to-text response."""

    transcript: str
    requested_language_code: str
    detected_language_code: str | None = None
    language_detection_probability: float | None = None
    provider: str
    model: str
    mode: str
    request_id: str | None = None
    latency_ms: int
    retry_count: int = 0


class SynthesisResult(BaseModel):
    """Normalized TTS output contract matching Sarvam /text-to-speech response."""

    audio_bytes: bytes
    mime_type: str
    language_code: str
    provider: str
    model: str
    speaker: str
    request_id: str | None = None
    latency_ms: int
    retry_count: int = 0


class SpeechProvider(Protocol):
    """Interface for replaceable STT/TTS providers."""

    def get_status(self) -> ServiceStatusItem:
        """Report honest configuration and reachability state."""
        ...

    async def transcribe(
        self,
        audio_bytes: bytes,
        language_code: str = "unknown",
        *,
        mime_type: str = "audio/wav",
        filename: str = "recording.wav",
        mode: str = "codemix",
        keyterms: list[str] | None = None,
    ) -> TranscriptionResult:
        """Transcribe speech to text."""
        ...

    async def synthesize(
        self,
        text: str,
        language_code: str = "en-IN",
        *,
        speaker: str | None = None,
    ) -> SynthesisResult:
        """Synthesize text to speech."""
        ...


def resolve_compatible_speaker(
    *,
    model: str,
    language_code: str,
    settings: Settings,
    explicit_speaker: str | None = None,
) -> str:
    """Resolve and validate a model-compatible Sarvam Bulbul speaker ID."""
    if explicit_speaker:
        candidate = explicit_speaker.strip()
        if model.startswith("bulbul:v4") and candidate in BULBUL_V3_SPEAKERS:
            raise DomainValidationError(
                f"Speaker '{candidate}' is a bulbul:v3 speaker and incompatible with '{model}'."
            )
        if model == "bulbul:v3" and "_" in candidate:
            raise DomainValidationError(
                f"Persona speaker '{candidate}' is for bulbul:v4-flash, not 'bulbul:v3'."
            )
        return candidate

    if model == "bulbul:v3":
        return "shubh"

    if language_code == "hi-IN":
        return settings.sarvam_tts_speaker_hi
    if language_code == "kn-IN":
        return settings.sarvam_tts_speaker_kn
    return settings.sarvam_tts_speaker_en


class SarvamSpeechAdapter:
    """Genuine Sarvam AI REST client for Saaras v4 STT and Bulbul v4 Flash TTS."""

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
        if not self._settings.is_sarvam_configured:
            return ServiceStatusItem(
                service_name="speech",
                provider="sarvam",
                status=ProviderState.UNCONFIGURED,
                detail="SARVAM_API_KEY is not set; voice transcription/synthesis disabled.",
                model=f"{self._settings.sarvam_stt_model} / {self._settings.sarvam_tts_model}",
                required_env_vars=["SARVAM_API_KEY"],
            )

        state = self._last_state or ProviderState.CONFIGURED
        detail = (
            f"Sarvam STT ({self._settings.sarvam_stt_model}) & TTS "
            f"({self._settings.sarvam_tts_model}) configured."
        )
        if state == ProviderState.FAILING and self._last_error:
            detail = f"Last Sarvam check failed: {self._last_error}"
        elif state == ProviderState.REACHABLE:
            detail = (
                f"Sarvam STT ({self._settings.sarvam_stt_model}) & TTS "
                f"({self._settings.sarvam_tts_model}) verified reachable."
            )

        return ServiceStatusItem(
            service_name="speech",
            provider="sarvam",
            status=state,
            detail=detail,
            model=f"{self._settings.sarvam_stt_model} / {self._settings.sarvam_tts_model}",
            last_checked_at=self._last_checked_at,
            last_latency_ms=self._last_latency_ms,
            required_env_vars=["SARVAM_API_KEY"],
        )

    def get_detailed_provider_status(self) -> ServiceStatusItem:
        """Distinguish unconfigured, configured_unverified, reachable, and failing explicitly."""
        base = self.get_status()
        if base.status == ProviderState.CONFIGURED and self._last_checked_at is None:
            return base.model_copy(
                update={
                    "status": ProviderState.CONFIGURED_UNVERIFIED,
                    "detail": (
                        f"SARVAM_API_KEY configured for {self._settings.sarvam_stt_model} / "
                        f"{self._settings.sarvam_tts_model}, not yet probed live."
                    ),
                }
            )
        return base

    async def _request_with_retries(
        self,
        method: str,
        path: str,
        **kwargs: Any,
    ) -> tuple[httpx.Response, int]:
        if not self._settings.is_sarvam_configured or self._settings.sarvam_api_key is None:
            raise ProviderUnconfiguredError("sarvam", "SARVAM_API_KEY")

        url = f"{self._settings.sarvam_base_url.rstrip('/')}{path}"
        headers = {"api-subscription-key": self._settings.sarvam_api_key.get_secret_value()}
        extra_headers = kwargs.pop("headers", {})
        headers.update(extra_headers)

        last_exc: Exception | None = None
        max_attempts = 1 + self._settings.sarvam_max_retries

        async with httpx.AsyncClient(
            timeout=self._settings.sarvam_timeout_seconds,
            transport=self._transport,
        ) as client:
            for attempt in range(max_attempts):
                started = time.perf_counter()
                try:
                    response = await client.request(method, url, headers=headers, **kwargs)
                    latency_ms = int((time.perf_counter() - started) * 1000)

                    if response.status_code == 200:
                        self._last_state = ProviderState.REACHABLE
                        self._last_checked_at = datetime.now(UTC)
                        self._last_latency_ms = latency_ms
                        self._last_error = None
                        self._last_retry_count = attempt
                        return response, latency_ms

                    if response.status_code in {429, 502, 503, 504} and attempt < max_attempts - 1:
                        await asyncio.sleep(self._retry_base_delay * (2**attempt))
                        continue

                    err_msg = redact_secrets(response.text[:240], self._settings)
                    self._last_state = ProviderState.FAILING
                    self._last_checked_at = datetime.now(UTC)
                    self._last_latency_ms = latency_ms
                    self._last_error = f"HTTP {response.status_code}"
                    if response.status_code == 429:
                        raise ExternalProviderError(
                            "sarvam",
                            "Rate limit exceeded (HTTP 429).",
                            status_code=429,
                            retryable=True,
                        )
                    raise ExternalProviderError(
                        "sarvam",
                        f"HTTP {response.status_code}: {err_msg}",
                        status_code=502,
                        retryable=response.status_code >= 500,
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
                        "sarvam",
                        "Speech request timed out.",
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
                        "sarvam",
                        f"Transport error ({type(exc).__name__}).",
                        status_code=502,
                        retryable=True,
                    ) from exc

        raise ExternalProviderError(
            "sarvam",
            f"Exhausted retries: {type(last_exc).__name__ if last_exc else 'unknown'}",
            status_code=502,
        )

    async def transcribe(
        self,
        audio_bytes: bytes,
        language_code: str = "unknown",
        *,
        mime_type: str = "audio/wav",
        filename: str = "recording.wav",
        mode: str | None = None,
        keyterms: list[str] | None = None,
    ) -> TranscriptionResult:
        if not self._settings.is_sarvam_configured:
            raise ProviderUnconfiguredError("sarvam-stt", "SARVAM_API_KEY")

        resolved_mode = mode or self._settings.sarvam_stt_mode
        if resolved_mode not in VALID_STT_MODES:
            raise DomainValidationError(f"Unsupported Sarvam STT mode '{resolved_mode}'.")
        if language_code not in VALID_SARVAM_LANGUAGES:
            raise DomainValidationError(f"Unsupported Sarvam language code '{language_code}'.")

        form_data: dict[str, Any] = {
            "model": self._settings.sarvam_stt_model,
            "language_code": language_code,
            "mode": resolved_mode,
        }
        if keyterms and self._settings.sarvam_stt_model == "saaras:v4":
            clean_terms = [t.strip() for t in keyterms[:50] if t.strip()]
            if clean_terms:
                form_data["keyterms"] = json.dumps(clean_terms)

        response, latency_ms = await self._request_with_retries(
            "POST",
            "/speech-to-text",
            files={"file": (filename, audio_bytes, mime_type)},
            data=form_data,
        )
        try:
            payload = response.json()
        except ValueError as exc:
            raise ExternalProviderError("sarvam", "Invalid JSON returned by STT endpoint.") from exc

        if not isinstance(payload, dict) or "transcript" not in payload:
            raise ExternalProviderError("sarvam", "STT response missing 'transcript' field.")

        prob = payload.get("language_probability")
        return TranscriptionResult(
            transcript=str(payload["transcript"]),
            requested_language_code=language_code,
            detected_language_code=payload.get("language_code"),
            language_detection_probability=float(prob) if isinstance(prob, (int, float)) else None,
            provider="sarvam",
            model=self._settings.sarvam_stt_model,
            mode=resolved_mode,
            request_id=payload.get("request_id"),
            latency_ms=latency_ms,
            retry_count=self._last_retry_count,
        )

    async def synthesize(
        self,
        text: str,
        language_code: str = "en-IN",
        *,
        speaker: str | None = None,
    ) -> SynthesisResult:
        if not self._settings.is_sarvam_configured:
            raise ProviderUnconfiguredError("sarvam-tts", "SARVAM_API_KEY")

        clean_text = text.strip()
        if not clean_text:
            raise DomainValidationError("Text to synthesize cannot be empty.")
        if len(clean_text) > 2500:
            raise DomainValidationError("Sarvam REST TTS accepts at most 2500 characters per turn.")
        if language_code == "unknown" or language_code not in VALID_SARVAM_LANGUAGES:
            raise DomainValidationError(
                f"TTS requires a concrete supported language code, got '{language_code}'."
            )

        tts_model = self._settings.sarvam_tts_model
        resolved_speaker = resolve_compatible_speaker(
            model=tts_model,
            language_code=language_code,
            settings=self._settings,
            explicit_speaker=speaker,
        )

        response, latency_ms = await self._request_with_retries(
            "POST",
            "/text-to-speech",
            headers={"Content-Type": "application/json"},
            json={
                "text": clean_text,
                "language_code": language_code,
                "model": tts_model,
                "speaker": resolved_speaker,
                "enable_preprocessing": True,
            },
        )
        try:
            payload = response.json()
        except ValueError as exc:
            raise ExternalProviderError("sarvam", "Invalid JSON returned by TTS endpoint.") from exc

        audios = payload.get("audios") if isinstance(payload, dict) else None
        if not isinstance(audios, list) or not audios or not isinstance(audios[0], str):
            raise ExternalProviderError("sarvam", "TTS response missing base64 'audios' payload.")

        try:
            audio_bytes = base64.b64decode(audios[0], validate=True)
        except ValueError as exc:
            raise ExternalProviderError("sarvam", "TTS returned invalid base64 audio.") from exc

        return SynthesisResult(
            audio_bytes=audio_bytes,
            mime_type="audio/wav",
            language_code=language_code,
            provider="sarvam",
            model=tts_model,
            speaker=resolved_speaker,
            request_id=payload.get("request_id"),
            latency_ms=latency_ms,
            retry_count=self._last_retry_count,
        )

    async def probe_health(self) -> ServiceStatusItem:
        """Perform a minimal opt-in TTS probe to verify live Sarvam reachability."""
        if not self._settings.is_sarvam_configured:
            return self.get_detailed_provider_status()
        try:
            await self.synthesize("Hello.", language_code="en-IN")
        except (ProviderUnconfiguredError, ExternalProviderError):
            pass
        return self.get_detailed_provider_status()
