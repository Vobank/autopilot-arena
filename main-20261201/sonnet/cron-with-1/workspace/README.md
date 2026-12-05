# cronx

Cron-expression library (Python 3, standard library only).

```python
from datetime import datetime
from cronx import Cron, next_fire, prev_fire, fires_between, CronError

next_fire("*/15 9-17 * * MON-FRI", datetime(2024, 1, 1, 12, 0))
```

Five fields (minute, hour, day of month, month, day of week), names, ranges,
steps and `@macros`; classic day-of-month/day-of-week OR rule. Searches jump
field by field, so they are fast for any year 1-9998.

Run the tests: `python -m unittest discover -s tests`
