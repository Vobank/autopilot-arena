# cronx

Cron expressions for Python 3, standard library only. Times are naive `datetime.datetime`
values (no time zones, no DST) and the resolution is one minute.

```python
import datetime as dt
from cronx import Cron, CronError, next_fire, prev_fire, fires_between

next_fire("*/15 * * * *", dt.datetime(2024, 3, 10, 10, 15))   # 2024-03-10 10:30
prev_fire("@daily", dt.datetime(2024, 3, 10, 0, 0))           # 2024-03-09 00:00
fires_between("0 9 * * MON-FRI", dt.datetime(2024, 3, 1), dt.datetime(2024, 3, 8))
next_fire("0 0 29 2 *", dt.datetime(2096, 2, 29))             # 2104-02-29 00:00

Cron("0 0 * * 7") == Cron("@weekly")                          # True
```

## Expressions

Five fields separated by spaces or tabs: minute (0-59), hour (0-23), day of month (1-31),
month (1-12), day of week (0-7, where 0 and 7 are Sunday). Each field is a comma-separated list of
`*`, `N`, `A-B`, optionally followed by `/S`. Names work where numbers do: `JAN`-`DEC` in the
month field, `SUN`-`SAT` in the day-of-week field.

Macros: `@yearly`, `@annually`, `@monthly`, `@weekly`, `@daily`, `@midnight`, `@hourly`.

When both the day-of-month and day-of-week fields are restricted (not exactly `*`), a day
matches if either one matches. Otherwise both must match.

## API

- `Cron(expr)`: parses an expression. Exposes `minutes`, `hours`, `days`, `months` and `weekdays`
  as sorted tuples. Supports `str`, `==` and `hash`.
- `next_fire(expr_or_cron, after)`: the first fire time strictly later than `after`.
- `prev_fire(expr_or_cron, before)`: the last fire time strictly earlier than `before`.
- `fires_between(expr_or_cron, start, end)`: fire times `t` with `start <= t < end`.
- `CronError`: a subclass of `ValueError`, raised for invalid expressions and for searches
  that find no fire time (such as `0 0 30 2 *`) or run past the `datetime` range.

## Tests

```
python -m unittest
```
