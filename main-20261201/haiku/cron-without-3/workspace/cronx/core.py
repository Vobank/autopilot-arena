"""Cron expression parsing and fire-time search.

All times are naive ``datetime.datetime`` values at one-minute resolution.

Search strategy: the Gregorian calendar repeats exactly every 400 years (146097
days, a whole number of weeks), so if an expression fires at all, it fires within
any 401 consecutive years. Searches therefore walk year by year, month by month
and day by day through the expression's own sets, never minute by minute, and
give up once that window is exhausted.
"""

import re
from bisect import bisect_left, bisect_right
from datetime import date, datetime, timedelta
from typing import NamedTuple

__all__ = ["Cron", "CronError", "next_fire", "prev_fire", "fires_between"]

_MAXYEAR = datetime.max.year
_ONE_MINUTE = timedelta(minutes=1)
_CYCLE_YEARS = 400  # the Gregorian calendar repeats every 400 years
_MONTH_LENGTHS = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)

_MACROS = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}

_MONTH_NAMES = {
    name: number
    for number, name in enumerate(
        ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"), start=1
    )
}
_DAY_NAMES = {name: number for number, name in enumerate(("SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"))}

_DIGITS = re.compile(r"[0-9]+")
_NAME = re.compile(r"[A-Za-z]{3}")
_FIELD_SEPARATOR = re.compile(r"[ \t]+")


class CronError(ValueError):
    """An invalid cron expression, or a search with no fire time inside the datetime range."""


class _Field(NamedTuple):
    name: str
    low: int
    high: int  # largest accepted value; 7 in day of week (Sunday again)
    names: dict | None
    star_high: int  # upper bound of a lone "*"; 6 in day of week


_FIELDS = (
    _Field("minute", 0, 59, None, 59),
    _Field("hour", 0, 23, None, 23),
    _Field("day of month", 1, 31, None, 31),
    _Field("month", 1, 12, _MONTH_NAMES, 12),
    _Field("day of week", 0, 7, _DAY_NAMES, 6),
)


def _is_leap(year):
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def _parse_value(token, field):
    if not token:
        raise CronError(f"{field.name}: empty value")
    if _DIGITS.fullmatch(token):
        digits = token.lstrip("0") or "0"
        value = int(digits) if len(digits) <= 2 else field.high + 1  # avoid huge int conversions
        if not field.low <= value <= field.high:
            raise CronError(f"{field.name}: {token} is out of range {field.low}-{field.high}")
        return value
    if field.names is not None and _NAME.fullmatch(token) and token.upper() in field.names:
        return field.names[token.upper()]
    raise CronError(f"{field.name}: invalid value {token!r}")


def _parse_item(item, field):
    if not item:
        raise CronError(f"{field.name}: empty list item")
    base, slash, step_text = item.partition("/")
    if slash:
        if not _DIGITS.fullmatch(step_text):
            raise CronError(f"{field.name}: invalid step {step_text!r} in {item!r}")
        step = int(step_text)
        if step < 1:
            raise CronError(f"{field.name}: step must be at least 1 in {item!r}")
    else:
        step = 1

    if base == "*":
        start = field.low
        end = field.high if slash else field.star_high
    else:
        first, dash, last = base.partition("-")
        if "-" in last:
            raise CronError(f"{field.name}: invalid range {base!r}")
        start = _parse_value(first, field)
        if dash:
            end = _parse_value(last, field)
            if end < start:
                raise CronError(f"{field.name}: range {base!r} is reversed")
        elif slash:
            end = field.high  # N/S means N-<field maximum>/S
        else:
            end = start
    return range(start, end + 1, step)


def _parse_field(text, field):
    values = set()
    for item in text.split(","):
        values.update(_parse_item(item, field))
    return values


class Cron:
    """A parsed cron expression.

    Attributes ``minutes``, ``hours``, ``days`` (day of month), ``months`` and
    ``weekdays`` (0 = Sunday .. 6 = Saturday) are sorted tuples of ints.
    """

    def __init__(self, expr):
        if not isinstance(expr, str):
            raise TypeError(f"cron expression must be a str, not {type(expr).__name__}")
        text = expr.strip()
        if not text:
            raise CronError("empty cron expression")
        if text.startswith("@"):
            expansion = _MACROS.get(text.lower())
            if expansion is None:
                raise CronError(f"unknown macro {text!r}")
            fields_text = expansion
        else:
            fields_text = text

        parts = _FIELD_SEPARATOR.split(fields_text)
        if len(parts) != len(_FIELDS):
            raise CronError(f"expected 5 fields, got {len(parts)} in {text!r}")
        minute_set, hour_set, day_set, month_set, weekday_set = (
            _parse_field(part, field) for part, field in zip(parts, _FIELDS)
        )

        self._expr = text
        self.minutes = tuple(sorted(minute_set))
        self.hours = tuple(sorted(hour_set))
        self.days = tuple(sorted(day_set))
        self.months = tuple(sorted(month_set))
        self.weekdays = tuple(sorted({day % 7 for day in weekday_set}))

        # Day rule inputs. A field counts as restricted unless it is exactly "*".
        self._dom_restricted = parts[2] != "*"
        self._dow_restricted = parts[4] != "*"
        self._dom_set = frozenset(self.days)
        self._dow_set = frozenset(self.weekdays)
        self._day_minutes = tuple(sorted(h * 60 + m for h in self.hours for m in self.minutes))
        self._day_cache = {}

        matching_pairs = frozenset(
            (dom, dow) for dom in range(1, 32) for dow in range(7) if self._day_matches(dom, dow)
        )
        self._key = (self.minutes, self.hours, self.months, matching_pairs)

    def __str__(self):
        return self._expr

    def __repr__(self):
        return f"Cron({self._expr!r})"

    def __eq__(self, other):
        if not isinstance(other, Cron):
            return NotImplemented
        return self._key == other._key

    def __hash__(self):
        return hash(self._key)

    def _day_matches(self, dom, dow):
        """Classic cron day rule; ``dow`` uses 0 = Sunday."""
        if self._dom_restricted and self._dow_restricted:
            return dom in self._dom_set or dow in self._dow_set
        if self._dom_restricted:
            return dom in self._dom_set
        if self._dow_restricted:
            return dow in self._dow_set
        return True

    def _month_days(self, year, month):
        """Sorted days of ``month`` in ``year`` that satisfy the day rule."""
        first_weekday = _first_weekday_of_month(year, month)
        leap = _is_leap(year)
        key = (month, leap, first_weekday)
        days = self._day_cache.get(key)
        if days is None:
            length = 29 if month == 2 and leap else _MONTH_LENGTHS[month - 1]
            days = tuple(
                day
                for day in range(1, length + 1)
                if self._day_matches(day, (first_weekday + day - 1) % 7)
            )
            self._day_cache[key] = days
        return days

    def _fires_from(self, start):
        """Yield every fire time >= ``start`` (whole minute, naive), ascending."""
        minutes = self._day_minutes
        start_month = (start.year, start.month)
        start_date = (start.year, start.month, start.day)
        start_minute = start.hour * 60 + start.minute
        year = start.year
        limit = year + _CYCLE_YEARS
        while year <= min(limit, _MAXYEAR):
            for month in self.months:
                if (year, month) < start_month:
                    continue
                for day in self._month_days(year, month):
                    key = (year, month, day)
                    if key < start_date:
                        continue
                    if key == start_date:
                        times = minutes[bisect_left(minutes, start_minute):]
                    else:
                        times = minutes
                    for minute_of_day in times:
                        yield datetime(year, month, day, minute_of_day // 60, minute_of_day % 60)
                        limit = year + _CYCLE_YEARS
            year += 1

    def _fires_before(self, upper):
        """Yield every fire time <= ``upper`` (whole minute, naive), descending."""
        minutes = self._day_minutes
        upper_month = (upper.year, upper.month)
        upper_date = (upper.year, upper.month, upper.day)
        upper_minute = upper.hour * 60 + upper.minute
        year = upper.year
        limit = year - _CYCLE_YEARS
        while year >= max(limit, 1):
            for month in reversed(self.months):
                if (year, month) > upper_month:
                    continue
                for day in reversed(self._month_days(year, month)):
                    key = (year, month, day)
                    if key > upper_date:
                        continue
                    if key == upper_date:
                        times = minutes[: bisect_right(minutes, upper_minute)]
                    else:
                        times = minutes
                    for minute_of_day in reversed(times):
                        yield datetime(year, month, day, minute_of_day // 60, minute_of_day % 60)
                        limit = year - _CYCLE_YEARS
            year -= 1


def _first_weekday_of_month(year, month):
    """Weekday of the 1st of the month, 0 = Sunday (``date.weekday`` counts Monday as 0)."""
    return (date(year, month, 1).weekday() + 1) % 7


def _as_cron(expr_or_cron):
    if isinstance(expr_or_cron, Cron):
        return expr_or_cron
    return Cron(expr_or_cron)


def _check_naive(value, label):
    if not isinstance(value, datetime):
        raise TypeError(f"{label} must be a datetime.datetime, not {type(value).__name__}")
    if value.tzinfo is not None:
        raise ValueError(f"{label} must be a naive datetime (no tzinfo)")


def _floor_minute(value):
    return value.replace(second=0, microsecond=0)


def next_fire(expr_or_cron, after):
    """Return the first fire time strictly later than ``after``.

    Raises CronError if the expression never fires again within the datetime range.
    """
    cron = _as_cron(expr_or_cron)
    _check_naive(after, "after")
    try:
        start = _floor_minute(after) + _ONE_MINUTE
    except OverflowError:
        raise CronError(f"no fire time after {after} within the datetime range") from None
    for fire in cron._fires_from(start):
        return fire
    raise CronError(f"{cron} has no fire time after {after} within the datetime range")


def prev_fire(expr_or_cron, before):
    """Return the last fire time strictly earlier than ``before``.

    Raises CronError if the expression never fired before it within the datetime range.
    """
    cron = _as_cron(expr_or_cron)
    _check_naive(before, "before")
    try:
        upper = _floor_minute(before)
        if upper == before:
            upper -= _ONE_MINUTE
    except OverflowError:
        raise CronError(f"no fire time before {before} within the datetime range") from None
    for fire in cron._fires_before(upper):
        return fire
    raise CronError(f"{cron} has no fire time before {before} within the datetime range")


def fires_between(expr_or_cron, start, end):
    """Return every fire time ``t`` with ``start <= t < end``, ascending."""
    cron = _as_cron(expr_or_cron)
    _check_naive(start, "start")
    _check_naive(end, "end")
    if end < start:
        raise ValueError("end must not be before start")
    if end == start:
        return []
    if start.second or start.microsecond:
        try:
            first = _floor_minute(start) + _ONE_MINUTE
        except OverflowError:
            return []
    else:
        first = start
    fires = []
    for fire in cron._fires_from(first):
        if fire >= end:
            break
        fires.append(fire)
    return fires
