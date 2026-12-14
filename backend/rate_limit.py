"""Configurable in-memory rate limiting for the localhost development API."""

import os
import threading
import time
from collections import defaultdict, deque


def _setting(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be an integer.") from exc
    if value < minimum or value > maximum:
        raise RuntimeError(f"{name} must be between {minimum} and {maximum}.")
    return value


class DevelopmentRateLimiter:
    """Apply fixed-window limits per client IP and sensitive route group."""

    def __init__(self) -> None:
        self._requests: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def retry_after(self, client_ip: str, path: str) -> int | None:
        """Return retry seconds when a configured request bucket is exhausted."""
        enabled = os.getenv("CAMPUSCARE_RATE_LIMIT_ENABLED", "true").strip().lower()
        if enabled not in {"true", "false"}:
            raise RuntimeError("CAMPUSCARE_RATE_LIMIT_ENABLED must be true or false.")
        if enabled == "false" or not path.startswith("/api/"):
            return None

        window = _setting("CAMPUSCARE_RATE_LIMIT_WINDOW_SECONDS", 60, 1, 3600)
        buckets = [
            ("all", _setting("CAMPUSCARE_RATE_LIMIT_REQUESTS", 120, 1, 10000))
        ]
        if path in {
            "/api/auth/login", "/api/platform/bootstrap",
            "/api/platform/colleges/register",
        } or path.endswith("/admin-password-reset"):
            buckets.append(
                ("auth", _setting("CAMPUSCARE_AUTH_RATE_LIMIT_REQUESTS", 8, 1, 1000))
            )
        elif "/students" in path and path.endswith("/register"):
            buckets.append(
                ("auth", _setting("CAMPUSCARE_AUTH_RATE_LIMIT_REQUESTS", 8, 1, 1000))
            )
        elif "/students" in path and "email-otp" in path:
            buckets.append(
                ("student_enrollment", _setting("CAMPUSCARE_OTP_RATE_LIMIT_REQUESTS", 5, 1, 1000))
            )
        now = time.monotonic()
        with self._lock:
            for bucket, limit in buckets:
                timestamps = self._requests[(client_ip, bucket)]
                while timestamps and timestamps[0] <= now - window:
                    timestamps.popleft()
                if len(timestamps) >= limit:
                    return max(1, int(timestamps[0] + window - now + 0.999))
            for bucket, _ in buckets:
                self._requests[(client_ip, bucket)].append(now)
            if len(self._requests) > 2048:
                cutoff = now - window
                stale = [
                    key for key, timestamps in self._requests.items()
                    if not timestamps or timestamps[-1] <= cutoff
                ]
                for key in stale:
                    self._requests.pop(key, None)
        return None
