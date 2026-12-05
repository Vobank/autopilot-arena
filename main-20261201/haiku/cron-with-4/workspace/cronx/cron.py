"""Parsing of cron expressions into expanded, sorted field values."""

from __future__ import annotations

import re

__all__ = ["Cron", "CronError"]


class CronError(ValueError):
    """An invalid cron expression, or a search that cannot produce a fire time."""


_MONTH_NAMES = {
    name: number
    for number, name in enumerate(
        ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"), start=1
    )
}
_DAY_NAMES = {name: number for number, name in enumerate(("SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"))}

# (field name, lowest value, highest value, name table)
_MINUTE = ("minute", 0, 59, None)
_HOUR = ("hour", 0, 23, None)
_DAY_OF_MONTH = ("day of month", 1, 31, None)
_MONTH = ("month", 1, 12, _MONTH_NAMES)
_DAY_OF_WEEK = ("day of week", 0, 7, _DAY_NAMES)

_MACROS = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}

# Days per month, February allowed 29 days (leap years exist in every 400-year cycle).
_MAX_DAYS = (31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)

_DIGITS = re.compile(r"[0-9]+")
_FIELD_SEPARATOR = re.compile(r"[ \t]+")
_MAX_DIGITS = 9


_HUGE = 10**9  # any value beyond every field maximum


def _number(text, overflow=None):
    """Return the value of a plain ASCII decimal literal, or None if text is not one.

    Literals too long to be a field value return ``overflow`` (steps use it: any huge step behaves
    like "one value").
    """
    if not _DIGITS.fullmatch(text):
        return None
    significant = text.lstrip("0")
    if len(significant) > _MAX_DIGITS:
        return overflow
    return int(significant or "0")


def _value(text, field, low, high, names):
    """A single value: a number in range, or a name from the field's name table."""
    if names is not None and text.isascii() and text.upper() in names:
        return names[text.upper()]
    number = _number(text)
    if number is None:
        raise CronError(f"{field}: invalid value {text!r}")
    if not low <= number <= high:
        raise CronError(f"{field}: value {number} is out of range {low}-{high}")
    return number


def _expand(text, spec, is_day_of_week):
    """Expand one field (comma-separated items) into a sorted tuple of values."""
    field, low, high, names = spec
    values = set()
    for item in text.split(","):
        if not item:
            raise CronError(f"{field}: empty item in {text!r}")
        base, slash, step_text = item.partition("/")
        step = 1
        if slash:
            step = _number(step_text, overflow=_HUGE)
            if step is None:
                raise CronError(f"{field}: invalid step in {item!r}")
            if step < 1:
                raise CronError(f"{field}: step must be at least 1 in {item!r}")
        if base == "*":
            first = low
            last = 6 if is_day_of_week else high
        elif "-" in base:
            left, _, right = base.partition("-")
            first = _value(left, field, low, high, names)
            last = _value(right, field, low, high, names)
            if first > last:
                raise CronError(f"{field}: range {base!r} starts after it ends")
        else:
            first = _value(base, field, low, high, names)
            last = high if slash else first
        for value in range(first, last + 1, step):
            values.add(0 if is_day_of_week and value == 7 else value)
    return tuple(sorted(values))


def _day_matches(days, weekdays, day_restricted, weekday_restricted, day, weekday):
    """The classic cron day rule: OR when both fields are restricted, else AND (a full field never restricts)."""
    day_ok = day in days
    weekday_ok = weekday in weekdays
    if day_restricted and weekday_restricted:
        return day_ok or weekday_ok
    return day_ok and weekday_ok


class Cron:
    """A parsed cron expression.

    Attributes ``minutes``, ``hours``, ``days``, ``months`` and ``weekdays`` are sorted tuples of
    the expanded values (weekdays: Sunday = 0).
    """

    __slots__ = (
        "_expr",
        "minutes",
        "hours",
        "days",
        "months",
        "weekdays",
        "_day_restricted",
        "_weekday_restricted",
        "_day_set",
        "_weekday_set",
        "_satisfiable",
        "_key",
    )

    def __init__(self, expr):
        if not isinstance(expr, str):
            raise TypeError(f"cron expression must be a str, not {type(expr).__name__}")
        text = expr.strip()
        if text.startswith("@"):
            expansion = _MACROS.get(text.lower()) if text.isascii() else None
            if expansion is None:
                raise CronError(f"unknown macro {text!r}")
            text = expansion
        fields = _FIELD_SEPARATOR.split(text) if text else []
        if len(fields) != 5:
            raise CronError(f"expected 5 fields, got {len(fields)} in {expr.strip()!r}")
        minute, hour, day, month, weekday = fields

        self._expr = expr.strip()
        self.minutes = _expand(minute, _MINUTE, False)
        self.hours = _expand(hour, _HOUR, False)
        self.days = _expand(day, _DAY_OF_MONTH, False)
        self.months = _expand(month, _MONTH, False)
        self.weekdays = _expand(weekday, _DAY_OF_WEEK, True)
        self._day_restricted = day != "*"
        self._weekday_restricted = weekday != "*"

        # A day-of-month restriction with no weekday restriction needs a real calendar day to exist.
        self._satisfiable = (
            self._weekday_restricted
            or not self._day_restricted
            or any(d <= _MAX_DAYS[m - 1] for m in self.months for d in self.days)
        )

        self._day_set = frozenset(self.days)
        self._weekday_set = frozenset(self.weekdays)
        mask = 0
        for d in range(1, 32):
            for w in range(7):
                if self.day_matches(d, w):
                    mask |= 1 << ((d - 1) * 7 + w)
        self._key = (self.minutes, self.hours, self.months, mask)

    def day_matches(self, day, weekday):
        """Whether a day of month (1-31) and a weekday (0-6, Sunday = 0) match under the day rule."""
        return _day_matches(
            self._day_set,
            self._weekday_set,
            self._day_restricted,
            self._weekday_restricted,
            day,
            weekday,
        )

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
