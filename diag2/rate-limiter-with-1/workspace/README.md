# ratelimit

Thread-safe, per-key token bucket rate limiter (Python 3, standard library only).

```python
from ratelimit import TokenBucket

bucket = TokenBucket(rate=5, capacity=10)   # 5 tokens/s, burst of 10
if bucket.allow("user-1"):
    ...
else:
    wait = bucket.retry_after("user-1")
```

API: `allow(key, cost)`, `retry_after(key, cost)`, `tokens(key)`, `reset(key=None)`.
Inject `clock=` (a zero-argument function returning seconds) for testing.

Run tests: `python -m unittest discover -s tests -t .`
