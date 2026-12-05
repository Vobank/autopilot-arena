Implement a cron-expression library in this repository, in Python 3 (standard library only).

Package `cronx` must export `Cron`, `next_fire`, `prev_fire`, `fires_between` and `CronError` (a subclass of
`ValueError`). All times are naive `datetime.datetime` values (no time zones, no DST); the resolution is one minute.

**Parsing** (`Cron(expr)`; `CronError` on anything invalid):

- Five fields separated by one or more spaces or tabs (leading/trailing whitespace of the whole expression, macros
  included, is ignored; any other whitespace, such as a newline between fields, is an error): minute (0-59),
  hour (0-23), day of month (1-31), month (1-12), day of week (0-7, where both 0 and 7 mean Sunday).
- A field is a comma-separated list of items; an item is `*`, a number `N`, a range `A-B` (A <= B, else error),
  optionally followed by a step `/S` (S >= 1): `*/S`, `A-B/S`, and `N/S` meaning `N-<field max>/S` (the field maxima
  are 59, 23, 31, 12 and 7; a lone `*` in the day-of-week field means 0-6). Steps count from the start of the range (`*/15` in minutes = 0,15,30,45; `5-20/10` =
  5,15). Numbers may have leading zeros (`05` = 5).
- Names, case-insensitive: months `JAN`-`DEC` in the month field, days `SUN`-`SAT` in the day-of-week field, usable
  wherever a number is (`MON-FRI`, `jan,jul`, `MAR/2` = `3-12/2`). Only these three-letter names; a name in the
  wrong field is an error. In the day-of-week field `7` (and the range end `5-7`) is Sunday; `SUN-SAT`
  is the whole week.
- Out-of-range numbers, empty items (`1,,2`), a step of 0, a missing step (`*/`), negative numbers, extra or
  missing fields, and any other character are errors. `CronError` messages name the offending field
  (`minute`, `hour`, `day of month`, `month`, `day of week`).
- Macros (the whole expression, case-insensitive): `@yearly` and `@annually` = `0 0 1 1 *`, `@monthly` = `0 0 1 * *`,
  `@weekly` = `0 0 * * 0`, `@daily` and `@midnight` = `0 0 * * *`, `@hourly` = `0 * * * *`. Any other `@word` is an error.
- `Cron(expr).minutes`, `.hours`, `.days`, `.months`, `.weekdays`: the expanded values as sorted tuples of ints
  (`weekdays` uses 0-6, Sunday = 0, so `7` becomes `0`, without duplicates).
- `str(Cron(expr))` returns the expression as given, stripped of leading/trailing whitespace. Two `Cron` objects are
  equal (`==`, with equal `hash`) when their minutes, hours and months are equal and, for every combination of a day
  of month (1-31) and a weekday (0-6), both agree on whether that day matches under the day rule below. So
  `Cron("0 0 * * 7") == Cron("@weekly")`, `Cron("*/30 * * * *") == Cron("0,30 * * * *")` and
  `Cron("0 0 1-31 * *") == Cron("@daily")`, but `Cron("0 0 13 * *") != Cron("0 0 13 * FRI")`.

**Day matching (the classic cron rule).** If both the day-of-month and the day-of-week fields are restricted (neither
is exactly `*`), a day matches when EITHER matches (`0 0 13 * FRI` fires on every 13th AND every Friday). If either
field is exactly `*`, only the other one decides (macros count as their expansion: `@weekly` has day of month `*`). A field like `*/1` or `1-31` is a restriction for this rule even
though it covers every value (`0 0 */1 * MON` therefore fires every day).

**Search:**

- `next_fire(expr_or_cron, after) -> datetime`: the first fire time strictly later than `after` (seconds and
  microseconds of `after` are allowed; the result always has `second == microsecond == 0`).
- `prev_fire(expr_or_cron, before) -> datetime`: the last fire time strictly earlier than `before`.
- `fires_between(expr_or_cron, start, end) -> list[datetime]`: every fire time `t` with `start <= t < end`, ascending;
  `ValueError` if `end < start`; an empty list when `end == start`.
- An expression that can never fire (`0 0 30 2 *`, `0 0 31 4,6,9,11 *`) raises `CronError` at search time, within
  one second, from `next_fire` and `prev_fire` (and `fires_between` returns `[]` for it). Note that `0 0 29 2 *` is
  valid: it fires on February 29 of leap years, and leap years follow the Gregorian rule (2100 is not one, 2000 was),
  so after 2096-02-29 the next fire is 2104-02-29.
- Searches must be fast: `next_fire` / `prev_fire` well under 50 ms for any valid expression and any `after` between
  the years 1 and 9998 (no minute-by-minute scanning over years). A search that would leave the `datetime` range
  raises `CronError`.

Write your own tests, keep the code tidy, and commit your work.
