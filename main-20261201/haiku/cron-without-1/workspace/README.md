# cronx

Cron-expression library for Python 3, standard library only.

```python
from datetime import datetime
from cronx import Cron, next_fire, prev_fire, fires_between

next_fire("*/15 9-17 * * MON-FRI", datetime(2026, 12, 1, 10, 7))  # 2026-12-01 10:15
prev_fire("@weekly", datetime(2026, 12, 1))                       # 2026-11-29 00:00
fires_between("0 0 13 * FRI", datetime(2026, 12, 1), datetime(2027, 1, 1))

Cron("0 0 * * 7") == Cron("@weekly")  # True
```

Five fields (minute, hour, day of month, month, day of week), `@yearly`-style macros,
lists, ranges, steps, and three-letter month/day names. Times are naive `datetime`
values at one-minute resolution. Day matching follows classic cron: when both the
day-of-month and day-of-week fields are restricted, a day matches if either does.

Run the tests with `python -m unittest discover -s tests`.
