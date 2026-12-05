# cronx

Cron-expression library (Python 3, standard library only).

```python
from datetime import datetime
from cronx import Cron, next_fire, prev_fire, fires_between, CronError

next_fire("*/15 9-17 * * MON-FRI", datetime(2024, 1, 1, 12, 7))  # 2024-01-01 12:15
Cron("@weekly").weekdays                                          # (0,)
```

Five fields (minute hour day-of-month month day-of-week), lists, ranges, steps,
month/day names and `@macros`. Classic day rule: if both day fields are
restricted, either may match. Times are naive, minute resolution. Searches
jump over the calendar, so they are fast for any year 1-9998; expressions that
can never fire raise `CronError`.

Tests: `python -m unittest discover -s tests -t .`
