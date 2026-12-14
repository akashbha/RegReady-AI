"""Simple sliding-window per-user rate limiter for chargeable voice and LLM endpoints."""

from __future__ import annotations

import time
from collections import defaultdict, deque

from app.core.exceptions import RateLimitExceededError


class SlidingWindowRateLimiter:
    """Thread-safe/async-safe single-process 60-second sliding-window limiter."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check_and_record(self, key: str, max_per_minute: int) -> None:
        now = time.monotonic()
        cutoff = now - 60.0
        bucket = self._hits[key]
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= max_per_minute:
            raise RateLimitExceededError(
                f"Exceeded {max_per_minute} voice/LLM requests per minute."
            )
        bucket.append(now)

    def reset(self) -> None:
        self._hits.clear()


_RATE_LIMITER = SlidingWindowRateLimiter()


def get_rate_limiter() -> SlidingWindowRateLimiter:
    """Return shared rate limiter instance."""
    return _RATE_LIMITER
