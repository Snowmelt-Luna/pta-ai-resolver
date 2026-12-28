"""Process-wide PTA rate limiting and 429 cooldown.

Every ``PtaClient`` (main window, sync worker, each solve worker) shares one
limiter because PTA enforces throttling per account/session, not per HTTP client.
When any client receives HTTP 429, the whole application enters a cooldown so a
solver burst cannot keep hammering the platform while sync is backing off.
"""

from __future__ import annotations

import random
import threading
import time

DEFAULT_MIN_INTERVAL = 0.35
DEFAULT_COOLDOWN = 6.0
MAX_COOLDOWN = 60.0


class PtaRateLimiter:
    """Shared pacing + global cooldown gate for all PTA requests."""

    def __init__(self, min_interval: float = DEFAULT_MIN_INTERVAL) -> None:
        self.min_interval = max(0.0, float(min_interval))
        self._lock = threading.Lock()
        self._last_request = 0.0
        self._cooldown_until = 0.0
        self.cooldowns = 0

    def wait(self) -> float:
        """Block until the next request is allowed; return seconds waited."""
        started = time.monotonic()
        with self._lock:
            target = max(self._last_request + self.min_interval, self._cooldown_until)
            wait = max(0.0, target - time.monotonic())
            if wait > 0:
                time.sleep(wait)
            self._last_request = time.monotonic()
        return time.monotonic() - started

    def penalize(self, retry_after: float | str | None = None, base: float = DEFAULT_COOLDOWN) -> float:
        """Extend the global cooldown after a 429; return the cooldown seconds."""
        delay: float | None = None
        if retry_after is not None:
            try:
                delay = float(retry_after)
            except (TypeError, ValueError):
                delay = None
        if delay is None or delay <= 0:
            delay = base
        delay = min(max(delay, 1.0), MAX_COOLDOWN)
        with self._lock:
            self._cooldown_until = max(self._cooldown_until, time.monotonic() + delay)
            self.cooldowns += 1
        return delay

    def cooldown_remaining(self) -> float:
        with self._lock:
            return max(0.0, self._cooldown_until - time.monotonic())

    def reset(self) -> None:
        with self._lock:
            self._cooldown_until = 0.0
            self._last_request = 0.0


def retry_delay(attempt: int, retry_after: float | str | None = None, base: float = 1.0) -> float:
    """Exponential backoff with jitter, honouring ``Retry-After`` when present."""
    if retry_after is not None:
        try:
            value = float(retry_after)
            if value > 0:
                return min(value, MAX_COOLDOWN)
        except (TypeError, ValueError):
            pass
    ceiling = min(base * (2 ** attempt), MAX_COOLDOWN)
    return random.uniform(ceiling * 0.7, ceiling * 1.3)


_limiter = PtaRateLimiter()


def global_limiter() -> PtaRateLimiter:
    return _limiter


class SubmissionGate:
    """Process-wide pacing for submit/debug/end-exam calls across all workers."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last_operation = 0.0

    def wait(self, min_interval: float) -> float:
        interval = max(0.0, float(min_interval or 0.0))
        started = time.monotonic()
        with self._lock:
            target = self._last_operation + interval
            delay = max(0.0, target - time.monotonic())
            if delay > 0:
                time.sleep(delay)
            self._last_operation = time.monotonic()
        return time.monotonic() - started

    def reset(self) -> None:
        with self._lock:
            self._last_operation = 0.0


_submission_gate = SubmissionGate()


def global_submission_gate() -> SubmissionGate:
    return _submission_gate
