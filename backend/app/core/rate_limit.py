"""In-memory login rate limiter.

A single process is used on the Render free tier, so process memory is enough.
For multiple workers, replace this with a shared store (for example Redis).
"""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from app.core.config import get_settings

settings = get_settings()


class LoginRateLimiter:
    def __init__(self) -> None:
        self._failures: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> deque[float]:
        bucket = self._failures[key]
        cutoff = now - settings.login_window_seconds
        while bucket and bucket[0] <= cutoff:
            bucket.popleft()
        return bucket

    def retry_after(self, ip: str, identifier: str) -> int:
        """Return seconds to wait when this pair is limited, else 0."""
        now = time.monotonic()
        identifier_key = f"id:{ip}:{identifier.strip().lower()}"
        ip_key = f"ip:{ip}"
        with self._lock:
            for key, limit in ((identifier_key, settings.login_max_attempts), (ip_key, settings.login_max_attempts * 4)):
                bucket = self._prune(key, now)
                if len(bucket) >= limit:
                    return max(1, int(settings.login_window_seconds - (now - bucket[0])) + 1)
        return 0

    def record_failure(self, ip: str, identifier: str) -> None:
        now = time.monotonic()
        with self._lock:
            for key in (f"id:{ip}:{identifier.strip().lower()}", f"ip:{ip}"):
                bucket = self._prune(key, now)
                bucket.append(now)

    def reset_identifier(self, ip: str, identifier: str) -> None:
        with self._lock:
            self._failures.pop(f"id:{ip}:{identifier.strip().lower()}", None)

    def clear(self) -> None:
        with self._lock:
            self._failures.clear()


login_rate_limiter = LoginRateLimiter()
