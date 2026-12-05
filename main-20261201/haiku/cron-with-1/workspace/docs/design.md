# cronx design notes

## Shape
- `cronx/expression.py`: parses a five-field expression or macro into expanded value sets
  (`Cron`), owns the day rule and value-based equality. No I/O, no time arithmetic.
- `cronx/search.py`: `next_fire`, `prev_fire`, `fires_between` over naive `datetime`.
  Pure functions on a `Cron`; they never scan minute by minute.

## Day rule
A day matches when, if either day field is exactly `*`, the other field decides; otherwise
either field matching is enough (classic cron). `*/1` and `1-31` count as restricted.

## Search
- Each search walks days, not minutes. A day is skipped whole when its month is not in
  `months`; a day that does not match is stepped over; on a matching day the time is found by
  bisecting a precomputed sorted list of `hour*60+minute` values.
- Forward search starts at the minute after `after` (floored); backward search at the minute
  before `before`. Results always have seconds and microseconds of zero.
- Impossible expressions: a valid expression fires within 8 years (the longest gap between
  leap years is 2096-2104), so a search that runs 129 months without a fire raises `CronError`.
  Calendar overflow past year 9999 or below year 1 also raises `CronError`.
- `fires_between` collects forward searches and stops on `CronError`, which then means no
  further fire exists in range.

## Equality
Two expressions are equal when minutes, hours and months agree and the set of matching
(day-of-month, weekday) pairs agrees. The pair set makes `0 0 * * 7 == @weekly` and
`0 0 13 * * != 0 0 13 * FRI` fall out of the same rule.

## Trade-offs
- Calendar arithmetic uses the stdlib `datetime`/`calendar` only; no time zones (spec).
- Search cost is bounded by ~130 months of day checks, so it is independent of `after`.
