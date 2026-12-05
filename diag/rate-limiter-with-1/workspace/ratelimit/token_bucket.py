import math
import threading
import time


def _is_number(value):
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


class TokenBucket:
    """Per-key token bucket limiter.

    Each key gets its own bucket, created full on first use and refilled
    continuously at `rate` tokens per second up to `capacity`.
    """

    def __init__(self, rate, capacity, clock=time.monotonic):
        if not _is_number(rate) or rate <= 0:
            raise ValueError("rate must be a number > 0")
        if not isinstance(capacity, int) or isinstance(capacity, bool) or capacity < 1:
            raise ValueError("capacity must be an int >= 1")
        self._rate = rate
        self._capacity = capacity
        self._clock = clock
        self._lock = threading.Lock()
        self._buckets = {}  # key -> [tokens, last_time]

    def _check_cost(self, cost):
        if not _is_number(cost) or cost < 1 or cost > self._capacity:
            raise ValueError("cost must be a number between 1 and capacity")

    def _refill(self, key):
        """Return the key's bucket state, refilled to now. Lock must be held."""
        now = self._clock()
        bucket = self._buckets.get(key)
        if bucket is None:
            bucket = self._buckets[key] = [float(self._capacity), now]
            return bucket
        elapsed = now - bucket[1]
        if elapsed > 0:  # a backwards clock counts as no time passing
            bucket[0] = min(self._capacity, bucket[0] + elapsed * self._rate)
            bucket[1] = now
        return bucket

    def allow(self, key="default", cost=1):
        self._check_cost(cost)
        with self._lock:
            bucket = self._refill(key)
            if bucket[0] >= cost:
                bucket[0] -= cost
                return True
            return False

    def retry_after(self, key="default", cost=1):
        self._check_cost(cost)
        with self._lock:
            deficit = cost - self._refill(key)[0]
        return deficit / self._rate if deficit > 0 else 0.0

    def tokens(self, key="default"):
        with self._lock:
            return self._refill(key)[0]

    def reset(self, key=None):
        with self._lock:
            if key is None:
                self._buckets.clear()
            else:
                self._buckets.pop(key, None)
