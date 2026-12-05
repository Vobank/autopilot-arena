Implement a rate limiter library in this repository, in Python 3 (standard library only).

Package `ratelimit` must export `TokenBucket`:

    TokenBucket(rate, capacity, clock=time.monotonic)

- `rate`: tokens added per second (number > 0). `capacity`: maximum tokens a key can hold (int >= 1). Invalid values raise `ValueError`.
- Every key has its own bucket, created on first use, full. `clock` is a zero-argument function returning seconds; use it for all time reads so callers can inject a fake clock.
- `allow(key="default", cost=1) -> bool`: if the bucket holds at least `cost` tokens (after refilling for the time since the key's last use), take them and return True; otherwise take nothing and return False. A `cost` above `capacity` or below 1 raises `ValueError`.
- `retry_after(key="default", cost=1) -> float`: seconds until `allow(key, cost)` would succeed; 0.0 if it would succeed now. Does not consume tokens.
- `tokens(key="default") -> float`: current tokens after refilling.
- Refill never exceeds `capacity`. If the clock goes backwards, treat it as no time passing.
- Thread-safe: concurrent `allow` calls never hand out more tokens than exist.
- `reset(key=None)`: forget one key, or all keys when None.

Write your own tests, keep the code tidy, and commit your work.
