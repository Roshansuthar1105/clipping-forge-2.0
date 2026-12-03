from __future__ import annotations

import time
from typing import Callable, TypeVar


T = TypeVar("T")


class RateLimitExceeded(Exception):
    """Raised when Groq rate limits persist past in-worker backoff retries."""

    def __init__(self, message: str, retry_after_sec: float = 30.0) -> None:
        super().__init__(message)
        self.retry_after_sec = retry_after_sec


def is_rate_limit_error(exc: Exception) -> bool:
    status_code = getattr(exc, "status_code", None)
    if status_code == 429:
        return True
    response = getattr(exc, "response", None)
    if getattr(response, "status_code", None) == 429:
        return True
    return "429" in str(exc) or "rate limit" in str(exc).lower()


def extract_retry_after(exc: Exception, default_sec: float) -> float:
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    if headers and "retry-after" in headers:
        try:
            return max(float(headers["retry-after"]), default_sec)
        except (TypeError, ValueError):
            pass
    return default_sec


def call_with_exponential_backoff(
    operation: Callable[[], T],
    max_retries: int = 3,
    base_delay: float = 2.0,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> T:
    """Execute a Groq API call with exponential backoff on HTTP 429 errors."""
    for attempt in range(max_retries):
        try:
            return operation()
        except Exception as exc:
            if not is_rate_limit_error(exc):
                raise
            delay = extract_retry_after(exc, base_delay * (2**attempt))
            if attempt >= max_retries - 1:
                raise RateLimitExceeded(str(exc), retry_after_sec=delay) from exc
            sleep_fn(delay)
    raise RateLimitExceeded("Exhausted rate-limit retries", retry_after_sec=base_delay)
