"""Retry policies shared by every network-facing stage."""

from __future__ import annotations

from functools import wraps
from typing import Any, Callable, TypeVar

from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

T = TypeVar("T")

RETRYABLE_EXCEPTIONS: tuple[type[BaseException], ...] = (
    ConnectionError,
    TimeoutError,
    OSError,
)


def network_retry(max_attempts: int = 3, min_wait: float = 1.0, max_wait: float = 20.0):
    """Exponential-backoff retry for transient HTTP/GPU-job failures."""

    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @wraps(func)
        def wrapper(*args: Any, **kwargs: Any) -> T:
            retryer = retry(
                retry=retry_if_exception_type(RETRYABLE_EXCEPTIONS),
                stop=stop_after_attempt(max(1, max_attempts)),
                wait=wait_exponential(multiplier=min_wait, max=max_wait),
                reraise=True,
            )
            return retryer(func)(*args, **kwargs)

        return wrapper

    return decorator


def api_retry(max_attempts: int = 3, min_wait: float = 2.0, max_wait: float = 30.0):
    """Alias with longer waits, intended for third-party APIs with rate limits."""
    return network_retry(max_attempts, min_wait, max_wait)
