# cronx

A cron-expression library for Python 3 (standard library only).

```python
from datetime import datetime
from cronx import Cron, next_fire, prev_fire, fires_between, CronError

next_fire("*/15 9-17 * * MON-FRI", datetime(2026, 12, 1, 10, 7))   # 2026-12-01 10:15
prev_fire("@weekly", datetime(2026, 12, 1))                         # 2026-11-29 00:00 (Sunday)
fires_between("0 0 13 * FRI", datetime(2026, 12, 1), datetime(2027, 1, 1))
Cron("0 0 * * 7") == Cron("@weekly")                                # True
```

- Five fields (minute, hour, day of month, month, day of week) or one of the macros
  `@yearly`/`@annually`, `@monthly`, `@weekly`, `@daily`/`@midnight`, `@hourly`.
- Lists, ranges, steps, `JAN`–`DEC` and `SUN`–`SAT` names; 0 and 7 are Sunday.
- Classic day rule: when both day fields are restricted, a day matches if either does.
- Naive datetimes only, minute resolution. Invalid expressions and expressions that never fire
  raise `CronError` (a `ValueError`).

Run the tests from the repository root with `python -m unittest`.
