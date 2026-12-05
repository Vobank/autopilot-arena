"""Cron expression parsing and the immutable ``Cron`` value type."""

from __future__ import annotations

import re
from typing import Mapping, NamedTuple, Optional

__all__ = ["Cron", "CronError"]


class CronError(ValueError):
    """Raised for invalid cron expressions and for searches that have no result."""


class _Field(NamedTuple):
    name: str
    lo: int
    hi: int  # largest accepted value (7 for day of week, where 7 is Sunday)
    star_hi: int  # upper end of a bare ``*`` (6 for day of week)
    names: Optional[Mapping[str, int]]


_MONTH_NAMES = {
    name: number
    for number, name in enumerate(
        "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split(), start=1
    )
}
_DAY_NAMES = {
    name: number
    for number, name in enumerate("SUN MON TUE WED THU FRI SAT".split())
}

_FIELDS = (
    _Field("minute", 0, 59, 59, None),
    _Field("hour", 0, 23, 23, None),
    _Field("day of month", 1, 31, 31, None),
    _Field("month", 1, 12, 12, _MONTH_NAMES),
    _Field("day of week", 0, 7, 6, _DAY_NAMES),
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

_DIGITS = re.compile(r"[0-9]+")
_NAME = re.compile(r"[A-Za-z]{3}")


def _error(spec: _Field, message: str) -> CronError:
    return CronError(f"{spec.name} field: {message}")


def _value(text: str, spec: _Field) -> int:
    """Parse a single number or three-letter name, checking the field's range."""
    if not text:
        raise _error(spec, "missing value")
    if _DIGITS.fullmatch(text):
        number = int(text)
    elif _NAME.fullmatch(text):
        if spec.names is None:
            raise _error(spec, f"name {text!r} is not allowed in this field")
        if text.upper() not in spec.names:
            raise _error(spec, f"unknown name {text!r}")
        number = spec.names[text.upper()]
    else:
        raise _error(spec, f"invalid value {text!r}")
    if not spec.lo <= number <= spec.hi:
        raise _error(spec, f"value {number} out of range {spec.lo}-{spec.hi}")
    return number


def _parse_item(item: str, spec: _Field) -> range:
    """Parse one comma-separated item: ``*``, ``N``, ``A-B``, each optionally ``/S``."""
    if not item:
        raise _error(spec, "empty list item")
    base, slash, step_text = item.partition("/")
    step = 1
    if slash:
        if not step_text:
            raise _error(spec, "missing step after '/'")
        if not _DIGITS.fullmatch(step_text):
            raise _error(spec, f"invalid step {step_text!r}")
        step = int(step_text)
        if step < 1:
            raise _error(spec, "step must be at least 1")

    if base == "*":
        low, high = spec.lo, spec.star_hi
    elif "-" in base:
        start_text, _, end_text = base.partition("-")
        low, high = _value(start_text, spec), _value(end_text, spec)
        if low > high:
            raise _error(spec, f"range {base!r} runs backwards")
    else:
        low = _value(base, spec)
        high = spec.hi if slash else low  # ``N/S`` means ``N-<field max>/S``
    return range(low, high + 1, step)


def _parse_field(text: str, spec: _Field) -> set[int]:
    values: set[int] = set()
    for item in text.split(","):
        values.update(_parse_item(item, spec))
    return values


def _split_fields(text: str) -> list[str]:
    """Return the five field strings of an already-stripped expression."""
    if text.startswith("@"):
        expansion = _MACROS.get(text.lower())
        if expansion is None:
            raise CronError(f"unknown macro {text!r}")
        return expansion.split()
    if any(ch.isspace() and ch not in " \t" for ch in text):
        raise CronError("fields must be separated by spaces or tabs only")
    parts = text.split()
    if len(parts) != 5:
        raise CronError(f"expected 5 fields, found {len(parts)}")
    return parts


class Cron:
    """A parsed, immutable cron expression.

    Two instances are equal when they fire at the same times: the same minutes,
    hours and months, and the same set of (day of month, weekday) pairs match.
    """

    __slots__ = (
        "_expr",
        "_minutes",
        "_hours",
        "_days",
        "_months",
        "_weekdays",
        "_month_ok",
        "_day_ok",
        "_times",
        "_key",
    )

    def __init__(self, expr: str) -> None:
        if not isinstance(expr, str):
            raise TypeError(f"cron expression must be str, not {type(expr).__name__}")
        text = expr.strip()
        texts = _split_fields(text)
        minutes, hours, days, months, weekdays = (
            _parse_field(field_text, spec) for field_text, spec in zip(texts, _FIELDS)
        )

        self._expr = text
        self._minutes = tuple(sorted(minutes))
        self._hours = tuple(sorted(hours))
        self._days = tuple(sorted(days))
        self._months = tuple(sorted(months))
        self._weekdays = tuple(sorted({d % 7 for d in weekdays}))  # 7 -> 0 (Sunday)

        # Classic cron day rule: when both day fields are restricted (not exactly
        # "*"), either may match; otherwise both must match. A full set ("*")
        # always matches, so AND-ing is correct in the unrestricted case.
        either = texts[2] != "*" and texts[4] != "*"
        day_set, weekday_set = frozenset(days), frozenset(self._weekdays)
        self._day_ok = tuple(
            tuple(
                (d in day_set or w in weekday_set)
                if either
                else (d in day_set and w in weekday_set)
                for w in range(7)
            )
            for d in range(32)  # index 0 unused: days are 1-31
        )
        month_set = frozenset(months)
        self._month_ok = tuple(m in month_set for m in range(13))
        self._times = tuple(h * 60 + m for h in self._hours for m in self._minutes)

        matching = frozenset(
            (d, w) for d in range(1, 32) for w in range(7) if self._day_ok[d][w]
        )
        self._key = (self._minutes, self._hours, self._months, matching)

    @property
    def minutes(self) -> tuple[int, ...]:
        return self._minutes

    @property
    def hours(self) -> tuple[int, ...]:
        return self._hours

    @property
    def days(self) -> tuple[int, ...]:
        return self._days

    @property
    def months(self) -> tuple[int, ...]:
        return self._months

    @property
    def weekdays(self) -> tuple[int, ...]:
        return self._weekdays

    def __str__(self) -> str:
        return self._expr

    def __repr__(self) -> str:
        return f"Cron({self._expr!r})"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Cron):
            return NotImplemented
        return self._key == other._key

    def __hash__(self) -> int:
        return hash(self._key)
