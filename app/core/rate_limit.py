"""In-memory Sliding Window Counter rate limiter for FastAPI routes."""

import math
import threading
import time
from typing import Callable

from fastapi import Request

from ..config import Config
from .context import app_config_var


class RateLimitExceeded(Exception):
    """Raised when a caller exceeds an endpoint's sliding-window rate limit."""

    def __init__(self, retry_after: int, message: str):
        self.retry_after = max(1, int(retry_after))
        self.message = message
        super().__init__(message)


class SlidingWindowCounterLimiter:
    """Thread-safe in-memory Sliding Window Counter rate limiter using time.monotonic()."""

    _CLEANUP_INTERVAL = 256

    def __init__(self) -> None:
        self._lock = threading.Lock()
        # key -> (curr_window, prev_count, curr_count, window_seconds)
        self._buckets: dict[str, tuple[int, int, int, int]] = {}
        self._ops = 0

    def check(self, key: str, max_requests: int, window_seconds: int) -> tuple[bool, int]:
        """Check and consume 1 request token for key. Returns (allowed, retry_after_seconds)."""
        if max_requests <= 0 or window_seconds <= 0:
            return True, 0

        now = time.monotonic()
        now_window = int(now // window_seconds)
        elapsed = now - (now_window * window_seconds)

        with self._lock:
            self._ops += 1
            if self._ops >= self._CLEANUP_INTERVAL:
                self._ops = 0
                self._cleanup_expired_locked(now)

            entry = self._buckets.get(key)
            if entry is None:
                curr_window, prev_count, curr_count = now_window, 0, 0
            else:
                curr_window, prev_count, curr_count, entry_win_sec = entry
                if entry_win_sec != window_seconds:
                    curr_window, prev_count, curr_count = now_window, 0, 0
                elif now_window == curr_window + 1:
                    prev_count, curr_count, curr_window = curr_count, 0, now_window
                elif now_window > curr_window + 1:
                    prev_count, curr_count, curr_window = 0, 0, now_window

            weight = (window_seconds - elapsed) / window_seconds
            estimated = (prev_count * weight) + curr_count

            if estimated >= max_requests:
                self._buckets[key] = (curr_window, prev_count, curr_count, window_seconds)
                max_wait = max(1, math.ceil(window_seconds - elapsed))
                if curr_count >= max_requests or prev_count == 0:
                    retry_after = max_wait
                else:
                    raw_wait = (
                        window_seconds * (1.0 - (max_requests - curr_count) / prev_count)
                        - elapsed
                    )
                    retry_after = min(max_wait, max(1, math.floor(raw_wait) + 1))
                return False, retry_after

            curr_count += 1
            self._buckets[key] = (curr_window, prev_count, curr_count, window_seconds)
            return True, 0

    def _cleanup_expired_locked(self, now: float) -> None:
        expired = [
            k
            for k, (curr_window, _, _, win_sec) in self._buckets.items()
            if int(now // win_sec) - curr_window >= 2
        ]
        for k in expired:
            self._buckets.pop(k, None)

    def reset(self) -> None:
        """Clear all stored rate-limit buckets (used for test isolation)."""
        with self._lock:
            self._buckets.clear()
            self._ops = 0


rate_limiter = SlidingWindowCounterLimiter()


def get_client_ip(request: Request) -> str:
    """Return the direct client IP from request.client.host (never trusting X-Forwarded-For)."""
    if request.client and request.client.host:
        return str(request.client.host)
    return "unknown"


def normalize_email_key(email: str) -> str:
    """Normalize an email address for rate-limit keying."""
    return (email or "").strip().lower()


def _is_rate_limit_enabled() -> bool:
    cfg = app_config_var.get() or Config
    return bool(getattr(cfg, "RATE_LIMIT_ENABLED", True))


def enforce_limit(
    key: str,
    max_requests: int,
    window_seconds: int,
    message: str | None = None,
) -> None:
    """Check key against rate_limiter and raise RateLimitExceeded if blocked."""
    if not _is_rate_limit_enabled():
        return
    allowed, retry_after = rate_limiter.check(key, max_requests, window_seconds)
    if not allowed:
        msg = (
            message
            or f"You're sending requests too quickly. Please wait {retry_after} seconds and try again."
        ).format(retry_after=retry_after)
        raise RateLimitExceeded(retry_after=retry_after, message=msg)


def limit_by_user(
    bucket: str,
    max_requests: int,
    window_seconds: int,
    message: str | None = None,
) -> Callable:
    """FastAPI dependency factory limiting by authenticated user ID (fallback to client IP)."""

    def _dependency(request: Request) -> None:
        user = getattr(request.state, "user", None)
        if getattr(user, "is_authenticated", False) and getattr(user, "id", None) is not None:
            key = f"{bucket}:user:{user.id}"
        else:
            key = f"{bucket}:ip:{get_client_ip(request)}"
        enforce_limit(key, max_requests, window_seconds, message=message)

    return _dependency


def limit_by_ip(
    bucket: str,
    max_requests: int,
    window_seconds: int,
    message: str | None = None,
) -> Callable:
    """FastAPI dependency factory limiting by client IP address."""

    def _dependency(request: Request) -> None:
        key = f"{bucket}:ip:{get_client_ip(request)}"
        enforce_limit(key, max_requests, window_seconds, message=message)

    return _dependency
