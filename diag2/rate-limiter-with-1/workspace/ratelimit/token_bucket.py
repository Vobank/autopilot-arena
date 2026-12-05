"""Thread-safe, per-key token bucket rate limiter."""

import math
import threading
import time


class TokenBucket:
    """Per-key token buckets that refill continuously at ``rate`` tokens/second.

    Each key gets its own bucket, created full on first use. All time reads go
    through ``clock`` so tests can inject a fake clock.
    """

    def __init__(self, rate, capacity, clock=time.monotonic):
        if isinstance(rate, bool) or not isinstance(rate, (int, float)):
            raise ValueError("rate must be a number")
        if not math.isfinite(rate) or rate <= 0:
            raise ValueError("rate must be a finite number > 0")
        if isinstance(capacity, bool) or not isinstance(capacity, int) or capacity < 1:
            raise ValueError("capacity must be an int >= 1")
        self._rate = rate
        self._capacity = capacity
        self._clock = clock
        self._lock = threading.Lock()
        self._buckets = {}  # key -> [tokens, last_time]

    def _check_cost(self, cost):
        if isinstance(cost, bool) or not isinstance(cost, (int, float)):
            raise ValueError("cost must be a number")
        if not 1 <= cost <= self._capacity:
            raise ValueError(f"cost must be between 1 and {self._capacity}")

    def _refilled(self, key):
        """Return the key's bucket state after refilling. Caller holds the lock."""
        now = self._clock()
        bucket = self._buckets.get(key)
        if bucket is None:
            bucket = self._buckets[key] = [float(self._capacity), now]
            return bucket
        elapsed = now - bucket[1]
        if elapsed > 0:  # a backwards clock means no time passed
            bucket[0] = min(self._capacity, bucket[0] + elapsed * self._rate)
            bucket[1] = now
        return bucket

    def allow(self, key="default", cost=1):
        """Take ``cost`` tokens if available; return whether they were taken."""
        self._check_cost(cost)
        with self._lock:
            bucket = self._refilled(key)
            if bucket[0] >= cost:
                bucket[0] -= cost
                return True
            return False

    def retry_after(self, key="default", cost=1):
        """Seconds until ``allow(key, cost)`` would succeed (0.0 if now)."""
        self._check_cost(cost)
        with self._lock:
            missing = cost - self._refilled(key)[0]
        return missing / self._rate if missing > 0 else 0.0

    def tokens(self, key="default"):
        """Current token count for ``key`` after refilling."""
        with self._lock:
            return self._refilled(key)[0]

    def reset(self, key=None):
        """Forget one key, or every key when ``key`` is None."""
        with self._lock:
            if key is None:
                self._buckets.clear()
            else:
                self._buckets.pop(key, None)
