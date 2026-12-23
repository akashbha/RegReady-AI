"""Isolated bounded retry, pacing, Retry-After, and quota-stop helper for Phase 7."""

from __future__ import annotations

import asyncio
import random
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from app.core.exceptions import ExternalProviderError

_QUOTA_EXHAUSTED_MARKERS = (
    "daily",
    "quota exceeded",
    "billing",
    "resource_exhausted",
    "credit",
    "insufficient_quota",
)


def is_daily_quota_or_billing_exhausted(exc: Exception) -> bool:
    """Detect non-transient daily quota or billing exhaustion to halt cleanly."""
    msg = str(exc).lower()
    # Note: RPM 429 ("rate limit exceeded") is transient unless daily/billing marker present
    return any(m in msg for m in _QUOTA_EXHAUSTED_MARKERS) and "per minute" not in msg


def is_transient_provider_error(exc: Exception) -> tuple[bool, int | None, float | None]:
    """Return (is_retryable, status_code, retry_after_seconds)."""
    if isinstance(exc, ExternalProviderError):
        sc = getattr(exc, "status_code", None)
        ra = getattr(exc, "retry_after_seconds", None)
        retryable = bool(getattr(exc, "retryable", False)) or sc in {429, 502, 503, 504}
        return retryable, sc, ra
    msg = str(exc).lower()
    if "429" in msg or "rate limit" in msg:
        return True, 429, None
    if "503" in msg or "service unavailable" in msg or "high demand" in msg:
        return True, 503, None
    if "timeout" in msg or "timed out" in msg:
        return True, 504, None
    return False, None, None


@dataclass
class BoundedCallOutcome:
    """Sanitized outcome of one bounded provider call (never stores prompt/audio payloads)."""

    value: Any = None
    succeeded: bool = False
    first_attempt_succeeded: bool = False
    retry_assisted: bool = False
    attempts_used: int = 0
    error_code: int | None = None
    error_summary: str | None = None
    quota_exhausted: bool = False
    retry_events: list[dict[str, Any]] = field(default_factory=list)


async def execute_with_bounded_reliability[T](
    *,
    scenario_code: str,
    fn: Callable[[], Awaitable[T]],
    max_retries: int = 2,
    base_backoff_s: float = 4.0,
    max_backoff_s: float = 35.0,
    jitter_s: float = 1.5,
    deadline_monotonic: float | None = None,
    sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> BoundedCallOutcome:
    """Run an async provider call with bounded exponential backoff, jitter, and Retry-After."""
    attempts = 0
    retry_events: list[dict[str, Any]] = []
    max_total_attempts = 1 + max(0, max_retries)

    for attempt_idx in range(max_total_attempts):
        if deadline_monotonic is not None and time.monotonic() >= deadline_monotonic:
            return BoundedCallOutcome(
                succeeded=False,
                attempts_used=attempts,
                error_code=504,
                error_summary="Bounded overall evaluation time budget exceeded.",
                retry_events=retry_events,
            )

        attempts += 1
        try:
            val = await fn()
            return BoundedCallOutcome(
                value=val,
                succeeded=True,
                first_attempt_succeeded=(attempt_idx == 0),
                retry_assisted=(attempt_idx > 0),
                attempts_used=attempts,
                retry_events=retry_events,
            )
        except Exception as exc:
            if is_daily_quota_or_billing_exhausted(exc):
                return BoundedCallOutcome(
                    succeeded=False,
                    attempts_used=attempts,
                    error_code=getattr(exc, "status_code", 429),
                    error_summary=str(exc)[:180],
                    quota_exhausted=True,
                    retry_events=retry_events,
                )

            retryable, status_code, retry_after = is_transient_provider_error(exc)
            if not retryable or attempt_idx >= max_total_attempts - 1:
                return BoundedCallOutcome(
                    succeeded=False,
                    attempts_used=attempts,
                    error_code=status_code,
                    error_summary=str(exc)[:180],
                    retry_events=retry_events,
                )

            jitter = random.uniform(0.0, max(0.0, jitter_s))  # noqa: S311
            raw_wait = (
                retry_after
                if retry_after is not None
                else min(max_backoff_s, base_backoff_s * (2**attempt_idx) + jitter)
            )
            wait_s = round(min(max_backoff_s, max(0.0, raw_wait)), 3)

            if deadline_monotonic is not None and (time.monotonic() + wait_s) >= deadline_monotonic:
                return BoundedCallOutcome(
                    succeeded=False,
                    attempts_used=attempts,
                    error_code=status_code or 504,
                    error_summary="Bounded overall evaluation time budget reached before retry.",
                    retry_events=retry_events,
                )

            retry_events.append(
                {
                    "scenario_code": scenario_code,
                    "attempt": attempts,
                    "status_code": status_code,
                    "wait_seconds": wait_s,
                    "reason": str(exc)[:120],
                }
            )
            await sleep_fn(wait_s)

    return BoundedCallOutcome(
        succeeded=False,
        attempts_used=attempts,
        error_summary="Bounded retry loop exhausted.",
        retry_events=retry_events,
    )
