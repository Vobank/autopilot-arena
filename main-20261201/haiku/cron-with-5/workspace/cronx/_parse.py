"""Parsing of cron expressions into expanded value sets."""

from __future__ import annotations

import re
from typing import NamedTuple, Optional

__all__ = ["Cron", "CronError"]


class CronError(ValueError):
    """An invalid cron expression, or a search that has no answer."""


class _Field(NamedTuple):
    name: str
    lo: int
    hi: int  # largest number allowed in the field (day of week: 7, Sunday twice)
    star_hi: int  # upper bound of a lone "*" (day of week: 6)
    names: Optional[dict]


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

_FIELDS = (
    _Field("minute", 0, 59, 59, None),
    _Field("hour", 0, 23, 23, None),
    _Field("day of month", 1, 31, 31, None),
    _Field("month", 1, 12, 12, _MONTH_NAMES),
    _Field("day of week", 0, 7, 6, _DOW_NAMES),
)

_MACROS = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}

# "*" | number | name, optionally followed by "-" end; then optionally "/" step.
_ITEM_RE = re.compile(
    r"(?:(\*)|([0-9]+|[A-Za-z]+)(?:-([0-9]+|[A-Za-z]+))?)(?:/([0-9]+))?"
)
_SEPARATOR_RE = re.compile(r"[ \t]+")
_HUGE = 10**9  # any number this large is out of range for every field, or a step beyond all fields


def _number(token: str) -> int:
    digits = token.lstrip("0")
    if len(digits) > 9:
        return _HUGE
    return int(digits) if digits else 0


def _value(spec: _Field, token: str) -> int:
    if token[0] in "0123456789":
        number = _number(token)
        if number < spec.lo or number > spec.hi:
            raise CronError(f"{spec.name}: {token} is out of range {spec.lo}-{spec.hi}")
        return number
    upper = token.upper()
    if spec.names is None or upper not in spec.names:
        raise CronError(f"{spec.name}: unknown name '{token}'")
    return spec.names[upper]


def _parse_item(spec: _Field, item: str) -> range:
    match = _ITEM_RE.fullmatch(item)
    if match is None:
        if item == "":
            raise CronError(f"{spec.name}: empty list item")
        raise CronError(f"{spec.name}: invalid item '{item}'")
    star, first, second, step_text = match.groups()

    step = 1
    if step_text is not None:
        step = _number(step_text)
        if step == 0:
            raise CronError(f"{spec.name}: step must be at least 1 in '{item}'")

    if star is not None:
        upper = spec.hi if step_text is not None else spec.star_hi
        return range(spec.lo, upper + 1, step)

    start = _value(spec, first)
    if second is not None:
        end = _value(spec, second)
        if start > end:
            raise CronError(f"{spec.name}: range {first}-{second} runs backwards")
    elif step_text is not None:
        end = spec.hi  # "N/S" means "N-<field maximum>/S"
    else:
        return range(start, start + 1)
    return range(start, end + 1, step)


def _parse_field(spec: _Field, raw: str) -> set:
    values: set = set()
    for item in raw.split(","):
        values.update(_parse_item(spec, item))
    return values


class Cron:
    """A parsed cron expression with its expanded values.

    ``minutes``, ``hours``, ``days`` (day of month), ``months`` and ``weekdays``
    (0 = Sunday) are sorted tuples of ints. Two instances are equal when they
    fire at the same times, whatever spelling they were written in.
    """

    __slots__ = ("_text", "minutes", "hours", "days", "months", "weekdays", "_day_table", "_can_fire", "_key", "_frozen")

    def __init__(self, expr: str):
        if not isinstance(expr, str):
            raise TypeError(f"cron expression must be a str, not {type(expr).__name__}")
        text = expr.strip()
        if not text:
            raise CronError("empty cron expression")

        source = text
        if text.startswith("@"):
            source = _MACROS.get(text.lower())
            if source is None:
                raise CronError(f"unknown macro '{text}'")

        parts = _SEPARATOR_RE.split(source)
        if len(parts) != 5:
            raise CronError(f"expected 5 fields, got {len(parts)} in '{text}'")

        sets = [_parse_field(spec, raw) for spec, raw in zip(_FIELDS, parts)]
        minutes, hours, days, months, dow = sets
        dom_star = parts[2] == "*"
        dow_star = parts[4] == "*"

        self._text = text
        self.minutes = tuple(sorted(minutes))
        self.hours = tuple(sorted(hours))
        self.days = tuple(sorted(days))
        self.months = tuple(sorted(months))
        self.weekdays = tuple(sorted({value % 7 for value in dow}))

        both_restricted = not dom_star and not dow_star
        weekday_set = set(self.weekdays)
        table = []
        for day in range(32):
            if day == 0:  # day 0 does not exist: its row never matches
                table.extend([False] * 7)
                continue
            for weekday in range(7):
                day_hit = day in days
                weekday_hit = weekday in weekday_set
                if both_restricted:
                    table.append(day_hit or weekday_hit)
                else:
                    table.append(day_hit and weekday_hit)
        self._day_table = tuple(table)

        # Some calendar date in an allowed month must match the day rule. Every
        # (month, day) occurs with every weekday in some year (leap years make
        # February 29 possible), so the weekday does not need to line up.
        self._can_fire = any(
            self._day_matches(day, weekday)
            for month in self.months
            for day in range(1, _MAX_DAYS[month - 1] + 1)
            for weekday in range(7)
        )
        self._key = (self.minutes, self.hours, self.months, self._day_table)
        object.__setattr__(self, "_frozen", True)

    def __setattr__(self, name, value):
        if getattr(self, "_frozen", False):
            raise AttributeError("Cron objects are immutable")
        object.__setattr__(self, name, value)

    def __delattr__(self, name):
        raise AttributeError("Cron objects are immutable")

    def _day_matches(self, day: int, weekday: int) -> bool:
        """Whether a day of month and a weekday (0 = Sunday) match the day rule."""
        return self._day_table[day * 7 + weekday]

    def __str__(self) -> str:
        return self._text

    def __repr__(self) -> str:
        return f"Cron({self._text!r})"

    def __eq__(self, other) -> bool:
        if not isinstance(other, Cron):
            return NotImplemented
        return self._key == other._key

    def __hash__(self) -> int:
        return hash(self._key)


_MAX_DAYS = (31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)
