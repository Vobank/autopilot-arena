"""Cron expression parsing, expansion, equality and minute-level search.

All times are naive ``datetime.datetime`` values: no time zones, no DST, one-minute resolution.
"""

from __future__ import annotations

import functools
import re
from bisect import bisect_left, bisect_right
from datetime import datetime, timedelta

__all__ = ["Cron", "CronError"]


class CronError(ValueError):
    """An invalid cron expression, or a search that cannot produce a result."""


_ONE_MINUTE = timedelta(minutes=1)
_ONE_HOUR = timedelta(hours=1)
_ONE_DAY = timedelta(days=1)

# Safety net against non-terminating searches; valid expressions need a few hundred steps at most.
_MAX_STEPS = 1_000_000

_MONTH_NAMES = {
    name: number
    for number, name in enumerate(
        ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"), start=1
    )
}
_DOW_NAMES = {
    name: number
    for number, name in enumerate(("SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"))
}

_MACROS = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}

# (name, lowest value, highest value, name table or None)
_FIELDS = (
    ("minute", 0, 59, None),
    ("hour", 0, 23, None),
    ("day of month", 1, 31, None),
    ("month", 1, 12, _MONTH_NAMES),
    ("day of week", 0, 7, _DOW_NAMES),
)
_DOW_INDEX = 4
_DOM_INDEX = 2

_ITEM_RE = re.compile(r"(\*|[0-9A-Za-z]+)(?:-([0-9A-Za-z]+))?(?:/([0-9A-Za-z]*))?")
_DIGITS_RE = re.compile(r"[0-9]+")
_MAX_DIGITS = 9  # longer numbers are out of range for every field; rejecting them keeps int() cheap
_FIELD_SPLIT_RE = re.compile(r"[ \t]+")

_MAX_DAYS = {1: 31, 2: 29, 3: 31, 4: 30, 5: 31, 6: 30, 7: 31, 8: 31, 9: 30, 10: 31, 11: 30, 12: 31}


def _value(name, text, lo, hi, names, sunday_end=False):
    """One number or name, range-checked. ``sunday_end`` makes a SUN range end mean 7."""
    if _DIGITS_RE.fullmatch(text):
        if len(text.lstrip("0")) > _MAX_DIGITS:
            raise CronError(f"{name}: {text[:20]}... is out of range {lo}-{hi}")
        number = int(text)
    elif names is None:
        raise CronError(f"{name}: invalid value {text!r}")
    elif text.upper() in names:
        number = names[text.upper()]
        if sunday_end and number == 0:
            number = 7
    else:
        raise CronError(f"{name}: unknown name {text!r}")
    if not lo <= number <= hi:
        raise CronError(f"{name}: {text} is out of range {lo}-{hi}")
    return number


def _parse_item(name, item, lo, hi, names, is_dow):
    """Values of one comma-separated item, as an iterable of ints (day-of-week 7 kept as 7)."""
    if item == "":
        raise CronError(f"{name}: empty list item")
    match = _ITEM_RE.fullmatch(item)
    if match is None:
        raise CronError(f"{name}: invalid item {item!r}")
    base, end, step_text = match.groups()

    step = 1
    if step_text is not None:
        if step_text == "":
            raise CronError(f"{name}: missing step in {item!r}")
        if not _DIGITS_RE.fullmatch(step_text):
            raise CronError(f"{name}: step must be a number in {item!r}")
        if len(step_text.lstrip("0")) > _MAX_DIGITS:
            raise CronError(f"{name}: step is too large in {item!r}")
        step = int(step_text)
        if step < 1:
            raise CronError(f"{name}: step must be at least 1 in {item!r}")

    if base == "*":
        if end is not None:
            raise CronError(f"{name}: '*' cannot be a range in {item!r}")
        first, last = lo, hi
        if step_text is None and is_dow:
            last = 6  # a lone '*' in the day-of-week field means Sunday to Saturday
    else:
        first = _value(name, base, lo, hi, names)
        if end is not None:
            # SUN as a range end means Sunday = 7 only when the range does not already start on Sunday.
            last = _value(name, end, lo, hi, names, sunday_end=is_dow and first > 0)
            if first > last:
                raise CronError(f"{name}: range {base}-{end} runs backwards")
        elif step_text is not None:
            last = hi
        else:
            return (first,)
    return range(first, last + 1, step)


def _parse_field(name, text, lo, hi, names, is_dow):
    values = set()
    for item in text.split(","):
        values.update(_parse_item(name, item, lo, hi, names, is_dow))
    return values


def _weekday(moment):
    """Day of week with Sunday = 0 (Python's isoweekday is Monday = 1 ... Sunday = 7)."""
    return moment.isoweekday() % 7


@functools.lru_cache(maxsize=256)
def _compile(text):
    return Cron(text)


class Cron:
    """A parsed cron expression. Immutable; equal expressions fire at the same times."""

    __slots__ = (
        "_text",
        "_minutes",
        "_hours",
        "_days",
        "_months",
        "_weekdays",
        "_minute_set",
        "_hour_set",
        "_month_set",
        "_day_set",
        "_weekday_set",
        "_dom_star",
        "_dow_star",
        "_feasible",
        "_key",
    )

    def __init__(self, expr):
        if not isinstance(expr, str):
            raise CronError(f"expression must be a string, not {type(expr).__name__}")
        text = expr.strip()
        if text.startswith("@"):
            expansion = _MACROS.get(text.lower())
            if expansion is None:
                raise CronError(f"unknown macro {text!r}")
            fields = expansion.split()
        else:
            fields = _FIELD_SPLIT_RE.split(text)
            if len(fields) != len(_FIELDS):
                raise CronError(f"expected 5 fields, got {len(fields)}")

        values = [
            _parse_field(name, part, lo, hi, names, is_dow=(index == _DOW_INDEX))
            for index, ((name, lo, hi, names), part) in enumerate(zip(_FIELDS, fields))
        ]

        self._text = text
        self._minutes = tuple(sorted(values[0]))
        self._hours = tuple(sorted(values[1]))
        self._days = tuple(sorted(values[2]))
        self._months = tuple(sorted(values[3]))
        self._weekdays = tuple(sorted({0 if day == 7 else day for day in values[4]}))
        self._minute_set = frozenset(self._minutes)
        self._hour_set = frozenset(self._hours)
        self._month_set = frozenset(self._months)
        self._day_set = frozenset(self._days)
        self._weekday_set = frozenset(self._weekdays)
        self._dom_star = fields[_DOM_INDEX] == "*"
        self._dow_star = fields[_DOW_INDEX] == "*"

        # The day rule compares every (day of month, weekday) pair, so equality needs no calendar.
        matching_pairs = frozenset(
            (day, weekday)
            for day in range(1, 32)
            for weekday in range(7)
            if self._day_matches(day, weekday)
        )
        self._key = (self._minutes, self._hours, self._months, matching_pairs)

        # Impossible expressions (30 Feb, 31 April) raise at search time, not here.
        self._feasible = any(
            self._day_matches(day, weekday)
            for month in self._months
            for day in range(1, _MAX_DAYS[month] + 1)
            for weekday in range(7)
        )

    # --- public surface -------------------------------------------------------------------

    @property
    def minutes(self):
        return self._minutes

    @property
    def hours(self):
        return self._hours

    @property
    def days(self):
        return self._days

    @property
    def months(self):
        return self._months

    @property
    def weekdays(self):
        return self._weekdays

    def __str__(self):
        return self._text

    def __repr__(self):
        return f"Cron({self._text!r})"

    def __eq__(self, other):
        if not isinstance(other, Cron):
            return NotImplemented
        return self._key == other._key

    def __hash__(self):
        return hash(self._key)

    # --- matching ---------------------------------------------------------------------------

    def _day_matches(self, day, weekday):
        """The classic cron day rule for a day of month (1-31) and a weekday (0 = Sunday)."""
        if self._dom_star and self._dow_star:
            return True
        if self._dom_star:
            return weekday in self._weekday_set
        if self._dow_star:
            return day in self._day_set
        return day in self._day_set or weekday in self._weekday_set

    # --- search (internal; the public functions below wrap these) -----------------------

    def _require_feasible(self):
        if not self._feasible:
            raise CronError(f"expression {self._text!r} can never fire")

    def _at_or_after(self, moment):
        """First fire time >= moment (moment on a whole minute), or None past datetime.max."""
        steps = 0
        try:
            while True:
                steps += 1
                if steps > _MAX_STEPS:
                    raise CronError(f"search for {self._text!r} did not converge")
                if moment.month not in self._month_set:
                    moment = datetime(moment.year + (moment.month == 12), moment.month % 12 + 1, 1)
                elif not self._day_matches(moment.day, _weekday(moment)):
                    moment = datetime(moment.year, moment.month, moment.day) + _ONE_DAY
                elif moment.hour not in self._hour_set:
                    index = bisect_right(self._hours, moment.hour)
                    if index < len(self._hours):
                        moment = moment.replace(hour=self._hours[index], minute=0)
                    else:
                        moment = datetime(moment.year, moment.month, moment.day) + _ONE_DAY
                elif moment.minute not in self._minute_set:
                    index = bisect_right(self._minutes, moment.minute)
                    if index < len(self._minutes):
                        moment = moment.replace(minute=self._minutes[index])
                    else:
                        moment = moment.replace(minute=0) + _ONE_HOUR
                else:
                    return moment
        except (OverflowError, ValueError):
            return None

    def _at_or_before(self, moment):
        """Last fire time <= moment (moment on a whole minute), or None before datetime.min."""
        steps = 0
        try:
            while True:
                steps += 1
                if steps > _MAX_STEPS:
                    raise CronError(f"search for {self._text!r} did not converge")
                if moment.month not in self._month_set:
                    moment = datetime(moment.year, moment.month, 1) - _ONE_MINUTE
                elif not self._day_matches(moment.day, _weekday(moment)):
                    moment = datetime(moment.year, moment.month, moment.day) - _ONE_MINUTE
                elif moment.hour not in self._hour_set:
                    index = bisect_left(self._hours, moment.hour)
                    if index > 0:
                        moment = moment.replace(hour=self._hours[index - 1], minute=59)
                    else:
                        moment = datetime(moment.year, moment.month, moment.day) - _ONE_MINUTE
                elif moment.minute not in self._minute_set:
                    index = bisect_left(self._minutes, moment.minute)
                    if index > 0:
                        moment = moment.replace(minute=self._minutes[index - 1])
                    else:
                        moment = moment.replace(minute=0) - _ONE_MINUTE
                else:
                    return moment
        except (OverflowError, ValueError):
            return None

    def next_after(self, after):
        """The first fire time strictly later than ``after``."""
        self._require_feasible()
        try:
            start = after.replace(second=0, microsecond=0) + _ONE_MINUTE
        except OverflowError as error:
            raise CronError("search leaves the datetime range") from error
        found = self._at_or_after(start)
        if found is None:
            raise CronError(f"no fire time for {self._text!r} before datetime.max")
        return found

    def previous_before(self, before):
        """The last fire time strictly earlier than ``before``."""
        self._require_feasible()
        candidate = before.replace(second=0, microsecond=0)
        if candidate == before:
            try:
                candidate -= _ONE_MINUTE
            except OverflowError as error:
                raise CronError("search leaves the datetime range") from error
        found = self._at_or_before(candidate)
        if found is None:
            raise CronError(f"no fire time for {self._text!r} after datetime.min")
        return found

    def fires_between(self, start, end):
        """Every fire time t with start <= t < end, ascending. ``end`` must not precede ``start``."""
        if end < start:
            raise ValueError("end is before start")
        if end == start or not self._feasible:
            return []
        if start.second == 0 and start.microsecond == 0:
            cursor = start
        else:
            try:
                cursor = start.replace(second=0, microsecond=0) + _ONE_MINUTE
            except OverflowError:
                return []
        fires = []
        while True:
            found = self._at_or_after(cursor)
            if found is None or found >= end:
                return fires
            fires.append(found)
            try:
                cursor = found + _ONE_MINUTE
            except OverflowError:
                return fires


def compile_expression(expr_or_cron):
    """A ``Cron`` from an expression string (cached), or the given ``Cron``."""
    if isinstance(expr_or_cron, Cron):
        return expr_or_cron
    if isinstance(expr_or_cron, str):
        return _compile(expr_or_cron)
    return Cron(expr_or_cron)  # anything else is rejected with CronError
