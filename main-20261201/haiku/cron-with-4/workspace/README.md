# cronx

Classic five-field cron expressions in pure Python 3 (standard library only).

```python
from datetime import datetime
from cronx import Cron, CronError, next_fire, prev_fire, fires_between

next_fire("*/15 9-17 * * MON-FRI", datetime(2026, 12, 1, 10, 7))   # 2026-12-01 10:15
prev_fire("@weekly", datetime(2026, 12, 1))                        # 2026-11-29 00:00 (Sunday)
fires_between("0 0 13 * FRI", datetime(2026, 12, 1), datetime(2027, 1, 1))
Cron("0 0 * * 7") == Cron("@weekly")                               # True
```

## Syntax

- Fields: minute (0-59), hour (0-23), day of month (1-31), month (1-12), day of week (0-7, 0 and 7 are Sunday).
- Items: `*`, `N`, `A-B`, each optionally with `/S`; comma-separated lists.
  Steps count from the start of the range: `*/15` = 0,15,30,45; `5-20/10` = 5,15.
- Names (case-insensitive): `JAN`-`DEC`, `SUN`-`SAT`.
- Macros: `@yearly`, `@annually`, `@monthly`, `@weekly`, `@daily`, `@midnight`, `@hourly`.
- Day rule: if both day fields are restricted (not exactly `*`), a day matches when either does.

## API

- `Cron(expr)` — parsed expression; `.minutes`, `.hours`, `.days`, `.months`, `.weekdays`; equality by what fires.
- `next_fire(expr, after)` — first fire strictly after `after`.
- `prev_fire(expr, before)` — last fire strictly before `before`.
- `fires_between(expr, start, end)` — fires with `start <= t < end`, ascending.
- `CronError` — subclass of `ValueError`, raised for invalid expressions and for searches that cannot
  find a fire time (for example `0 0 30 2 *`, or running off the end of the `datetime` range).

All times are naive `datetime` values with one-minute resolution. Searches use calendar jumps, so they
take well under a millisecond even for leap-day expressions far from the starting point.

## Tests

    python -m unittest discover -s tests
