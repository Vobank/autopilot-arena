# cronx

Standard-library-only cron-expression library (naive datetimes, minute resolution).

```python
from datetime import datetime
from cronx import Cron, next_fire, prev_fire, fires_between, CronError

next_fire("*/15 9-17 * * MON-FRI", datetime(2024, 1, 1, 12, 7))  # 2024-01-01 12:15
```

Supports five fields, lists, ranges, steps, month/day names and `@macros`; classic
day-of-month/day-of-week OR rule. Searches are field-wise (no minute scanning).

Tests (stdlib unittest): `python -m unittest discover -s tests -t .`
