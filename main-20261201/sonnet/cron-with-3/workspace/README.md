# cronx

Cron-expression library (Python 3, standard library only).

```python
from datetime import datetime
from cronx import Cron, next_fire, prev_fire, fires_between, CronError

next_fire("*/15 9-17 * * MON-FRI", datetime(2024, 1, 5, 17, 50))
```

Five fields (minute, hour, day of month, month, day of week), names, steps,
ranges and `@macros`; naive datetimes at minute resolution. Searches jump over
the calendar instead of scanning minutes. Run tests: `python -m unittest discover -s tests -t .`
