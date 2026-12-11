import time
from collections import deque
from threading import Lock


class SlidingWindowRateLimiter:
    """In-memory sliding-window rate limiter keyed by user identifier."""

    def __init__(self, max_requests: int = 25, window_seconds: int = 60):
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._buckets: dict[str, deque[float]] = {}
        self._lock = Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            bucket = self._buckets.get(key)
            if bucket is None:
                bucket = deque()
                self._buckets[key] = bucket
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_requests:
                return False
            bucket.append(now)
            if len(self._buckets) > 5000:
                self._prune(cutoff)
            return True

    def _prune(self, cutoff: float) -> None:
        empty_keys = [
            k for k, q in self._buckets.items() if not q or q[-1] <= cutoff
        ]
        for k in empty_keys:
            del self._buckets[k]

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()
