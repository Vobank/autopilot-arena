"""Parsing of cron expressions into their expanded field values."""

from __future__ import annotations

import re
from collections import namedtuple

__all__ = ["Cron", "CronError"]


class CronError(ValueError):
    """An invalid cron expression, or a search that has no answer."""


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
    for number, name in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split(), 1)
}
_WEEKDAY_NAMES = {name: number for number, name in enumerate("SUN MON TUE WED THU FRI SAT".split())}

# wrap: the value that is folded onto 0 (day of week: 7 is Sunday), or None.
_Spec = namedtuple("_Spec", "label low high star_high names wrap")

_MINUTE_SPEC = _Spec("minute", 0, 59, 59, None, None)
_HOUR_SPEC = _Spec("hour", 0, 23, 23, None, None)
_DAY_SPEC = _Spec("day of month", 1, 31, 31, None, None)
_MONTH_SPEC = _Spec("month", 1, 12, 12, _MONTH_NAMES, None)
_WEEKDAY_SPEC = _Spec("day of week", 0, 7, 6, _WEEKDAY_NAMES, 7)

_NUMBER = re.compile(r"[0-9]+")
_NAME = re.compile(r"[A-Za-z]{3}")
_FIELD_SEPARATOR = re.compile(r"[ \t]+")


def _digits_value(token):
    """Integer value of a digit string. Huge numbers become a value no field accepts, not an error of Python's."""
    significant = token.lstrip("0") or "0"
    return int(significant) if len(significant) <= 18 else 10**18


def _fail(spec, text, reason):
    return CronError(f"{spec.label} field {text!r}: {reason}")


def _value(token, spec, text):
    """Return the integer a number or a name stands for in this field."""
    if _NUMBER.fullmatch(token):
        value = _digits_value(token)
    elif spec.names is not None and _NAME.fullmatch(token):
        if token.upper() not in spec.names:
            raise _fail(spec, text, f"unknown name {token!r}")
        return spec.names[token.upper()]
    else:
        raise _fail(spec, text, f"invalid value {token!r}")
    if not spec.low <= value <= spec.high:
        raise _fail(spec, text, f"value {value} out of range {spec.low}-{spec.high}")
    return value


def _expand_item(item, spec, text):
    base, slash, step_text = item.partition("/")
    if slash:
        if not step_text:
            raise _fail(spec, text, "missing step after '/'")
        if not _NUMBER.fullmatch(step_text):
            raise _fail(spec, text, f"invalid step {step_text!r}")
        step = _digits_value(step_text)
        if step < 1:
            raise _fail(spec, text, "step must be at least 1")
    else:
        step = 1

    if base == "":
        raise _fail(spec, text, "empty item")
    if base == "*":
        low, high = spec.low, spec.star_high
    elif "-" in base:
        start_text, dash, end_text = base.partition("-")
        if not dash or "-" in end_text:
            raise _fail(spec, text, f"invalid range {base!r}")
        low = _value(start_text, spec, text)
        high = _value(end_text, spec, text)
        if low > high:
            raise _fail(spec, text, f"range {base!r} starts after it ends")
    else:
        low = _value(base, spec, text)
        high = spec.high if slash else low
    return range(low, high + 1, step)


def _parse_field(text, spec):
    values = set()
    for item in text.split(","):
        for value in _expand_item(item, spec, text):
            values.add(0 if value == spec.wrap else value)
    return tuple(sorted(values))


class Cron:
    """A parsed cron expression.

    The expanded values are exposed as sorted tuples: ``minutes``, ``hours``,
    ``days`` (day of month), ``months`` and ``weekdays`` (0 = Sunday).
    """

    __slots__ = (
        "_expr",
        "_minutes",
        "_hours",
        "_days",
        "_months",
        "_weekdays",
        "_day_set",
        "_weekday_set",
        "_dom_star",
        "_dow_star",
        "_daytimes",
        "_key",
    )

    def __init__(self, expr):
        if not isinstance(expr, str):
            raise CronError(f"cron expression must be a string, not {type(expr).__name__}")
        text = expr.strip()
        if text.startswith("@"):
            if text.lower() not in _MACROS:
                raise CronError(f"unknown macro {text!r}")
            text = _MACROS[text.lower()]
        elif any(ch.isspace() and ch not in " \t" for ch in text):
            raise CronError(f"unexpected whitespace in {expr!r}: fields must be separated by spaces or tabs")

        parts = _FIELD_SEPARATOR.split(text)
        if len(parts) != 5:
            raise CronError(f"expected 5 fields, got {len(parts)} in {text!r}")
        minute, hour, day, month, weekday = parts

        self._expr = expr.strip()
        self._minutes = _parse_field(minute, _MINUTE_SPEC)
        self._hours = _parse_field(hour, _HOUR_SPEC)
        self._days = _parse_field(day, _DAY_SPEC)
        self._months = _parse_field(month, _MONTH_SPEC)
        self._weekdays = _parse_field(weekday, _WEEKDAY_SPEC)
        self._dom_star = day == "*"
        self._dow_star = weekday == "*"
        self._day_set = frozenset(self._days)
        self._weekday_set = frozenset(self._weekdays)
        self._daytimes = tuple(sorted(h * 60 + m for h in self._hours for m in self._minutes))

        matrix = frozenset(
            (dom, wd) for dom in range(1, 32) for wd in range(7) if self._matches_day(dom, wd)
        )
        self._key = (self._minutes, self._hours, self._months, matrix)

    def _matches_day(self, dom, wday):
        """The classic cron day rule for day-of-month ``dom`` and weekday ``wday`` (0 = Sunday)."""
        if self._dom_star:
            return wday in self._weekday_set
        if self._dow_star:
            return dom in self._day_set
        return dom in self._day_set or wday in self._weekday_set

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
        return self._expr

    def __repr__(self):
        return f"Cron({self._expr!r})"

    def __eq__(self, other):
        if not isinstance(other, Cron):
            return NotImplemented
        return self._key == other._key

    def __hash__(self):
        return hash(self._key)
