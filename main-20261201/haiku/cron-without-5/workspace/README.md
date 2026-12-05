# cronx

Cron expressions for Python 3 (standard library only). Times are naive `datetime.datetime`
values at one-minute resolution; there are no time zones and no DST handling.

```python
from datetime import datetime
from cronx import Cron, next_fire, prev_fire, fires_between

next_fire("*/15 9-17 * * MON-FRI", datetime(2026, 12, 1, 10, 7))   # 2026-12-01 10:15
prev_fire("@daily", datetime(2026, 12, 1))                          # 2026-11-30 00:00
fires_between("0 0 13 * FRI", datetime(2026, 12, 1), datetime(2027, 1, 1))
Cron("0 0 * * 7") == Cron("@weekly")                                # True
```

Supported: five fields (minute, hour, day of month, month, day of week), lists, ranges,
steps, month and weekday names, and the macros `@yearly`, `@annually`, `@monthly`,
`@weekly`, `@daily`, `@midnight` and `@hourly`. A day matches under the classic cron rule:
when both day fields are restricted, either one may match.

Invalid expressions raise `cronx.CronError` (a `ValueError`). Expressions that can never
fire, such as `0 0 30 2 *`, raise `CronError` from `next_fire` and `prev_fire`, and
`fires_between` returns `[]` for them.

## Tests

```
python -m unittest
```
