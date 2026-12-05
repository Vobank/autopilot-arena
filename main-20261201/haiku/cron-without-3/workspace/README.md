# cronx

A cron-expression library for Python 3 with no dependencies.

```python
from datetime import datetime
from cronx import Cron, CronError, next_fire, prev_fire, fires_between

next_fire("*/15 9-17 * * MON-FRI", datetime(2026, 12, 1, 10, 7))   # 2026-12-01 10:15
prev_fire("@hourly", datetime(2026, 12, 1, 10, 0))                  # 2026-12-01 09:00
fires_between("0 0 13 * FRI", datetime(2026, 12, 1), datetime(2027, 1, 1))
# the 13th of each month and every Friday, ascending

Cron("0 0 * * 7") == Cron("@weekly")   # True: 7 is Sunday, like 0
```

## Syntax

Five space- or tab-separated fields: minute (0-59), hour (0-23), day of month (1-31),
month (1-12), day of week (0-7, where 0 and 7 are Sunday).

- A field is a comma-separated list of items: `*`, `N`, `A-B`, each optionally followed by `/S`.
- `*/S` steps through the full field, `A-B/S` steps from `A`, and `N/S` means `N-<field max>/S`.
- Names are case-insensitive: `JAN`-`DEC` in the month field, `SUN`-`SAT` in the day-of-week field.
- Macros: `@yearly`/`@annually`, `@monthly`, `@weekly`, `@daily`/`@midnight`, `@hourly`.

Day rule: if both day-of-month and day-of-week are restricted (neither is exactly `*`),
a day matches when either field matches. If either field is exactly `*`, only the other
field decides.

## API

- `Cron(expr)`: parses the expression. Exposes `minutes`, `hours`, `days`, `months`
  and `weekdays` as sorted tuples. Instances compare and hash by the set of fire times
  they describe.
- `next_fire(expr_or_cron, after)`: first fire time strictly after `after`.
- `prev_fire(expr_or_cron, before)`: last fire time strictly before `before`.
- `fires_between(expr_or_cron, start, end)`: fire times `t` with `start <= t < end`.
- `CronError` (a `ValueError`) is raised for invalid expressions, and by `next_fire`/`prev_fire`
  when the expression has no fire time in the datetime range (e.g. `0 0 30 2 *`).

All datetimes are naive, with one-minute resolution. There are no time zones and no DST.

## Tests

```
python -m unittest discover -s tests -v
```
