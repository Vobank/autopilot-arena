# cronx

Cron expressions for Python 3, standard library only. Naive `datetime` values, no time zones, minute resolution.

```python
from datetime import datetime
from cronx import Cron, next_fire, prev_fire, fires_between, CronError

next_fire("*/15 9-17 * * MON-FRI", datetime(2026, 12, 1, 9, 14))   # 2026-12-01 09:15
prev_fire("@weekly", datetime(2026, 12, 1))                          # 2026-11-29 00:00
fires_between("0 0 13 * FRI", datetime(2026, 12, 1), datetime(2027, 1, 1))
Cron("0 0 * * 7") == Cron("@weekly")                                 # True
```

## Syntax

- Five fields: minute (0-59), hour (0-23), day of month (1-31), month (1-12), day of week (0-7, 0 and 7 = Sunday).
- Items: `*`, `N`, `A-B`, each optionally with `/S`. `*/15`, `5-20/10`, `MAR/2`, `MON-FRI`, `jan,jul`.
- Day rule: if both day fields are restricted (not exactly `*`), a day matches when either does (classic cron).
- Macros: `@yearly`/`@annually`, `@monthly`, `@weekly`, `@daily`/`@midnight`, `@hourly`.

## API

- `Cron(expr)`: parsed expression with `minutes`, `hours`, `days`, `months`, `weekdays`; comparable and hashable by what it fires on.
- `next_fire(expr, after)` / `prev_fire(expr, before)`: strictly later / earlier fire time.
- `fires_between(expr, start, end)`: fire times with `start <= t < end`.
- `CronError` (a `ValueError`): invalid expressions, expressions that never fire (`0 0 30 2 *`), and searches that would leave the `datetime` range.

## Tests

    python -m unittest discover -s tests
