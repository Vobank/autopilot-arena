# cronx

A standard-library-only Python 3 library for five-field cron expressions.

```python
from datetime import datetime
from cronx import Cron, next_fire, prev_fire, fires_between

next_fire("0 0 29 2 *", datetime(2097, 3, 1))   # datetime(2104, 2, 29, 0, 0)
prev_fire("*/15 9-17 * * MON-FRI", datetime(2026, 12, 1, 9, 10))
fires_between("@hourly", datetime(2026, 12, 1), datetime(2026, 12, 2))  # 24 datetimes
Cron("0 0 * * 7") == Cron("@weekly")            # True
```

- Times are naive `datetime` values at one-minute resolution (no time zones, no DST).
- Fields: minute, hour, day of month, month, day of week (`0`-`7`, both `0` and `7` are Sunday).
  Supports lists, ranges, `*`, steps (`*/S`, `A-B/S`, `N/S`), three-letter month and day names,
  and the macros `@yearly`, `@annually`, `@monthly`, `@weekly`, `@daily`, `@midnight`, `@hourly`.
- Day matching uses the classic rule: if both day-of-month and day-of-week are restricted,
  a day matches when either does.
- Invalid expressions and searches with no result raise `CronError`, a subclass of `ValueError`.

## Tests

```
python -m unittest
```
