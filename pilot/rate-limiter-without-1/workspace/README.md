# ratelimit

Standard-library token bucket rate limiter.

```python
from ratelimit import TokenBucket

tb = TokenBucket(rate=5, capacity=10)
if not tb.allow("user-1"):
    wait = tb.retry_after("user-1")
```

Run tests: `python -m unittest discover -s tests -t .`
