# cronx

Cron expressions for naive `datetime` values, one-minute resolution, Python 3 standard library only.

```python
from datetime import datetime
from cronx import Cron, next_fire, prev_fire, fires_between, CronError

next_fire("*/15 * * * *", datetime(2026, 1, 1, 10, 0))   # 2026-01-01 10:15
prev_fire("@daily", datetime(2026, 1, 1, 0, 0))          # 2025-12-31 00:00
fires_between("0 9 * * MON-FRI", datetime(2026, 1, 1), datetime(2026, 1, 8))
Cron("0 0 * * 7") == Cron("@weekly")                      # True
```

- Five fields (minute, hour, day of month, month, day of week), or one of the macros
  `@yearly`, `@annually`, `@monthly`, `@weekly`, `@daily`, `@midnight`, `@hourly`.
- Lists, ranges, steps, names (`JAN`-`DEC`, `SUN`-`SAT`); `0` and `7` are both Sunday.
- Day rule: when both day fields are restricted, a day matches if either does (classic cron).
- Invalid input raises `CronError` (a `ValueError`); searches that can never match, or that would
  leave the `datetime` range, raise `CronError` too.

Tests: `python -m unittest discover -s tests`
