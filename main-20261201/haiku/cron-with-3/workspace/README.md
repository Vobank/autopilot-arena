# cronx

A cron-expression library for Python 3 with no dependencies (standard library only).

```python
from datetime import datetime
from cronx import Cron, next_fire, prev_fire, fires_between, CronError

next_fire("*/15 9-17 * * MON-FRI", datetime(2026, 12, 1, 10, 7))   # 2026-12-01 10:15
prev_fire("@daily", datetime(2026, 12, 1))                          # 2026-11-30 00:00
fires_between("0 */6 * * *", datetime(2026, 12, 1), datetime(2026, 12, 2))  # four fire times
Cron("0 0 13 * FRI") == Cron("0 0 13 * 5")                          # True
```

## Expressions

- Five fields: minute (0-59), hour (0-23), day of month (1-31), month (1-12), day of week (0-7, 0 and 7 are Sunday).
- Items: `*`, `N`, `A-B`, each optionally with `/S`; comma-separated lists.
- Names, case-insensitive: `JAN`-`DEC` in the month field, `SUN`-`SAT` in the day-of-week field.
- Macros: `@yearly`/`@annually`, `@monthly`, `@weekly`, `@daily`/`@midnight`, `@hourly`.
- Day rule (classic cron): when both day fields are restricted (not exactly `*`), a day matches if
  either matches; otherwise the restricted field alone decides.

## API

- `Cron(expr)`: parsed expression; `.minutes`, `.hours`, `.days`, `.months`, `.weekdays` hold the
  expanded values. Two `Cron` objects are equal when they fire at the same times.
- `next_fire(expr, after)`: first fire time strictly after `after`.
- `prev_fire(expr, before)`: last fire time strictly before `before`.
- `fires_between(expr, start, end)`: fire times with `start <= t < end`, ascending.
- `CronError` (a `ValueError`) is raised for invalid expressions, and by searches for expressions
  that never fire or that run past the `datetime` range.

All times are naive `datetime.datetime` values at one-minute resolution (no time zones, no DST).

## Tests

    python -m unittest discover -s tests -t .
