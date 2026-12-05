"""Cron expressions over naive datetimes, at one-minute resolution.

The public names are re-exported from :mod:`cronx`.
"""

import calendar
import datetime as _dt
import re
from bisect import bisect_left, bisect_right
from functools import lru_cache

__all__ = ["Cron", "CronError", "next_fire", "prev_fire", "fires_between"]


class CronError(ValueError):
    """An invalid cron expression, or a search that finds no fire time."""


_ONE_MINUTE = _dt.timedelta(minutes=1)
_ONE_MICROSECOND = _dt.timedelta(microseconds=1)

# The Gregorian calendar repeats every 400 years (146097 days is exactly 20871
# weeks), so every (month, day, weekday) combination that ever occurs occurs
# within any 400 consecutive years. A forward or backward search that visits
# this many months without a match will never find one.
_MAX_MONTHS_SCANNED = 400 * 12 + 1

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
        ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"),
        start=1,
    )
}
_DAY_NAMES = {
    name: number
    for number, name in enumerate(("SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"))
}

# (field name, smallest value, largest value, name table or None) per field.
_FIELDS = (
    ("minute", 0, 59, None),
    ("hour", 0, 23, None),
    ("day of month", 1, 31, None),
    ("month", 1, 12, _MONTH_NAMES),
    ("day of week", 0, 7, _DAY_NAMES),
)
_DAY_OF_WEEK = 4

_FIELD_CHARS = re.compile(r"[0-9A-Za-z*,/-]+")
_NUMBER = re.compile(r"[0-9]+")
_NAME = re.compile(r"[A-Za-z]{3}")
_FIELD_SEPARATOR = re.compile(r"[ \t]+")


def _parse_value(text, field, low, high, names):
    """A single number or name, checked against the field's bounds."""
    if _NUMBER.fullmatch(text):
        value = int(text)
        if not low <= value <= high:
            raise CronError(f"{field} value {value} is out of range {low}-{high}")
        return value
    if names is not None and _NAME.fullmatch(text) and text.upper() in names:
        return names[text.upper()]
    raise CronError(f"invalid {field} value {text!r}")


def _parse_item(item, field, low, high, names, is_day_of_week):
    """The values of one comma-separated item, as a range."""
    if not item:
        raise CronError(f"empty list item in {field} field")
    base, slash, step_text = item.partition("/")
    step = 1
    if slash:
        if not _NUMBER.fullmatch(step_text):
            raise CronError(f"missing or invalid step {step_text!r} in {field} field")
        step = int(step_text)
        if step < 1:
            raise CronError(f"step must be at least 1 in {field} field")

    if base == "*":
        # A lone "*" in the day-of-week field means Monday to Saturday.
        if is_day_of_week and not slash:
            start, end = 0, 6
        else:
            start, end = low, high
    elif "-" in base:
        first, _, last = base.partition("-")
        if not first or not last or "-" in last:
            raise CronError(f"invalid range {base!r} in {field} field")
        start = _parse_value(first, field, low, high, names)
        end = _parse_value(last, field, low, high, names)
        if start > end:
            raise CronError(f"range {base!r} is backwards in {field} field")
    else:
        start = _parse_value(base, field, low, high, names)
        end = high if slash else start
    return range(start, end + 1, step)


def _parse_field(text, index):
    """The sorted tuple of values one field expands to."""
    field, low, high, names = _FIELDS[index]
    if not _FIELD_CHARS.fullmatch(text):
        raise CronError(f"invalid character in {field} field {text!r}")
    is_day_of_week = index == _DAY_OF_WEEK
    values = set()
    for item in text.split(","):
        values.update(_parse_item(item, field, low, high, names, is_day_of_week))
    if is_day_of_week:
        values = {0 if value == 7 else value for value in values}
    return tuple(sorted(values))


def _day_table(days, weekdays, day_of_month_restricted, day_of_week_restricted):
    """``table[dom][weekday]`` tells whether that day matches.

    Row 0 is a placeholder that never matches, so the table can be compared as a whole.
    """
    day_set = frozenset(days)
    weekday_set = frozenset(weekdays)
    rows = [(False,) * 7]
    for dom in range(1, 32):
        row = []
        for weekday in range(7):
            dom_ok = dom in day_set
            weekday_ok = weekday in weekday_set
            if day_of_month_restricted and day_of_week_restricted:
                row.append(dom_ok or weekday_ok)
            else:
                row.append(dom_ok and weekday_ok)
        rows.append(tuple(row))
    return tuple(rows)


class Cron:
    """A parsed cron expression.

    ``minutes``, ``hours``, ``days`` (day of month), ``months`` and
    ``weekdays`` (0 = Sunday) are sorted tuples of the values the fields expand to.
    """

    def __init__(self, expr):
        if not isinstance(expr, str):
            raise TypeError(f"cron expression must be a str, not {type(expr).__name__}")
        text = expr.strip()
        if text.startswith("@"):
            expansion = _MACROS.get(text.lower())
            if expansion is None:
                raise CronError(f"unknown macro {text!r}")
            tokens = expansion.split()
        else:
            tokens = _FIELD_SEPARATOR.split(text)
        if len(tokens) != 5:
            raise CronError(f"expected 5 fields, got {len(tokens)}")

        self.minutes, self.hours, self.days, self.months, self.weekdays = (
            _parse_field(token, index) for index, token in enumerate(tokens)
        )
        self._expr = text
        self._month_set = frozenset(self.months)
        self._table = _day_table(
            self.days,
            self.weekdays,
            day_of_month_restricted=tokens[2] != "*",
            day_of_week_restricted=tokens[4] != "*",
        )
        self._key = (self.minutes, self.hours, self.months, self._table)
        self._month_cache = {}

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

    def _days_in_month(self, year, month):
        """The days of the month that match the day rule, ascending."""
        length = calendar.monthrange(year, month)[1]
        first_weekday = _dt.date(year, month, 1).isoweekday() % 7
        key = (length, first_weekday)
        days = self._month_cache.get(key)
        if days is None:
            days = tuple(
                day
                for day in range(1, length + 1)
                if self._table[day][(first_weekday + day - 1) % 7]
            )
            self._month_cache[key] = days
        return days

    def _time_at_or_after(self, hour, minute):
        """The earliest (hour, minute) of the day that is >= the given time."""
        for candidate_hour in self.hours:
            if candidate_hour < hour:
                continue
            floor = minute if candidate_hour == hour else 0
            index = bisect_left(self.minutes, floor)
            if index < len(self.minutes):
                return candidate_hour, self.minutes[index]
        return None

    def _time_at_or_before(self, hour, minute):
        """The latest (hour, minute) of the day that is <= the given time."""
        for candidate_hour in reversed(self.hours):
            if candidate_hour > hour:
                continue
            ceiling = minute if candidate_hour == hour else 59
            index = bisect_right(self.minutes, ceiling)
            if index > 0:
                return candidate_hour, self.minutes[index - 1]
        return None

    def _search_forward(self, start, limit=None):
        """The earliest fire time >= ``start`` (whole minute), or None.

        Stops with None once the search passes ``limit``'s month, if given,
        or after one full calendar cycle without a match.
        """
        year, month = start.year, start.month
        for scanned in range(_MAX_MONTHS_SCANNED):
            if limit is not None and (year, month) > (limit.year, limit.month):
                return None
            if month in self._month_set:
                for day in self._days_in_month(year, month):
                    if scanned == 0 and day < start.day:
                        continue
                    if scanned == 0 and day == start.day:
                        found = self._time_at_or_after(start.hour, start.minute)
                        if found is None:
                            continue
                        return _dt.datetime(year, month, day, *found)
                    return _dt.datetime(year, month, day, self.hours[0], self.minutes[0])
            month += 1
            if month > 12:
                month = 1
                year += 1
                if year > _dt.MAXYEAR:
                    return None
        return None

    def _search_backward(self, start):
        """The latest fire time <= ``start`` (whole minute), or None."""
        year, month = start.year, start.month
        for scanned in range(_MAX_MONTHS_SCANNED):
            if month in self._month_set:
                for day in reversed(self._days_in_month(year, month)):
                    if scanned == 0 and day > start.day:
                        continue
                    if scanned == 0 and day == start.day:
                        found = self._time_at_or_before(start.hour, start.minute)
                        if found is None:
                            continue
                        return _dt.datetime(year, month, day, *found)
                    return _dt.datetime(year, month, day, self.hours[-1], self.minutes[-1])
            month -= 1
            if month < 1:
                month = 12
                year -= 1
                if year < _dt.MINYEAR:
                    return None
        return None


@lru_cache(maxsize=256)
def _compile(expr):
    return Cron(expr)


def _coerce(expr_or_cron):
    if isinstance(expr_or_cron, Cron):
        return expr_or_cron
    return _compile(expr_or_cron)


def _floor_minute(moment):
    return moment.replace(second=0, microsecond=0)


def next_fire(expr_or_cron, after):
    """The first fire time strictly later than ``after``.

    Raises CronError if the expression never fires or the next fire time is
    beyond the range of ``datetime``.
    """
    cron = _coerce(expr_or_cron)
    try:
        start = _floor_minute(after) + _ONE_MINUTE
    except OverflowError:
        raise CronError(f"no fire time after {after}: beyond the datetime range") from None
    found = cron._search_forward(start)
    if found is None:
        raise CronError(
            f"no fire time after {after}: {cron} never fires, "
            "or the next one is beyond the datetime range"
        )
    return found


def prev_fire(expr_or_cron, before):
    """The last fire time strictly earlier than ``before``.

    Raises CronError if the expression never fires or the previous fire time is
    before the start of the ``datetime`` range.
    """
    cron = _coerce(expr_or_cron)
    try:
        start = _floor_minute(before - _ONE_MICROSECOND)
    except OverflowError:
        raise CronError(f"no fire time before {before}: before the datetime range") from None
    found = cron._search_backward(start)
    if found is None:
        raise CronError(
            f"no fire time before {before}: {cron} never fires, "
            "or the previous one is before the datetime range"
        )
    return found


def fires_between(expr_or_cron, start, end):
    """Every fire time ``t`` with ``start <= t < end``, ascending."""
    if end < start:
        raise ValueError(f"end {end} is before start {start}")
    if end == start:
        return []
    cron = _coerce(expr_or_cron)
    cursor = _floor_minute(start)
    if cursor != start:
        try:
            cursor += _ONE_MINUTE
        except OverflowError:
            return []

    results = []
    while True:
        found = cron._search_forward(cursor, limit=end)
        if found is None or found >= end:
            break
        results.append(found)
        try:
            cursor = found + _ONE_MINUTE
        except OverflowError:
            break
    return results
