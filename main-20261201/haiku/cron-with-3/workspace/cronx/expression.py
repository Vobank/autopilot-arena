"""Parsing and representation of five-field cron expressions."""

import re

__all__ = ["Cron", "CronError"]


class CronError(ValueError):
    """An invalid cron expression, or a search that cannot produce a fire time."""


# Field name, smallest and largest value as written in an expression.
_FIELDS = (
    ("minute", 0, 59),
    ("hour", 0, 23),
    ("day of month", 1, 31),
    ("month", 1, 12),
    ("day of week", 0, 7),
)

_MONTH_NAMES = {
    name: number
    for number, name in enumerate(
        ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"), 1
    )
}
_WEEKDAY_NAMES = {name: number for number, name in enumerate(("SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"))}
_NAMES = {"month": _MONTH_NAMES, "day of week": _WEEKDAY_NAMES}

_MACROS = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}

_NUMBER = re.compile(r"[0-9]+")
_ITEM = re.compile(r"(?P<start>\*|[0-9A-Za-z]+)(?:-(?P<end>[0-9A-Za-z]+))?(?:/(?P<step>[0-9]+))?")


def _value(text, field, low, high):
    """Return the integer a number or a three-letter name stands for."""
    if _NUMBER.fullmatch(text):
        number = int(text)
        if not low <= number <= high:
            raise CronError(f"{field}: value {text} is out of range {low}-{high}")
        return number
    names = _NAMES.get(field, {})
    if len(text) == 3 and text.isascii() and text.isalpha():
        if text.upper() in names:
            return names[text.upper()]
        raise CronError(f"{field}: unknown name {text!r}")
    raise CronError(f"{field}: invalid value {text!r}")


def _expand_item(item, field, low, high):
    """Return the values of one comma-separated item of a field."""
    match = _ITEM.fullmatch(item)
    if match is None:
        raise CronError(f"{field}: invalid item {item!r}")
    start, end, step = match.group("start", "end", "step")
    step_size = 1
    if step is not None:
        step_size = int(step)
        if step_size < 1:
            raise CronError(f"{field}: step must be at least 1 in {item!r}")
    if start == "*":
        if end is not None:
            raise CronError(f"{field}: '*' cannot start a range in {item!r}")
        first, last = low, high
    else:
        first = _value(start, field, low, high)
        if end is not None:
            last = _value(end, field, low, high)
            if first > last:
                raise CronError(f"{field}: range {item!r} starts after it ends")
        else:
            last = high if step is not None else first
    return range(first, last + 1, step_size)


def _parse_field(text, field, low, high):
    """Return the set of values a whole field stands for."""
    values = set()
    for item in text.split(","):
        if not item:
            raise CronError(f"{field}: empty item in {text!r}")
        if field == "day of week" and item == "*":
            values.update(range(0, 7))
        else:
            values.update(_expand_item(item, field, low, high))
    return values


class Cron:
    """A parsed cron expression.

    ``minutes``, ``hours``, ``days``, ``months`` and ``weekdays`` hold the expanded
    values as sorted tuples; ``weekdays`` uses 0-6 with Sunday = 0.
    """

    def __init__(self, expr):
        if not isinstance(expr, str):
            raise CronError(f"expression must be a string, not {type(expr).__name__}")
        source = expr.strip()
        if any(char.isspace() and char not in " \t" for char in source):
            raise CronError("fields must be separated by spaces or tabs only")
        text = source
        if text.startswith("@"):
            macro = _MACROS.get(text.lower())
            if macro is None:
                raise CronError(f"unknown macro {text!r}")
            text = macro
        parts = re.split(r"[ \t]+", text) if text else []
        if len(parts) != 5:
            raise CronError(f"expected 5 fields, got {len(parts)}")

        values = [
            _parse_field(part, field, low, high) for part, (field, low, high) in zip(parts, _FIELDS)
        ]
        self._source = source
        self.minutes = tuple(sorted(values[0]))
        self.hours = tuple(sorted(values[1]))
        self.days = tuple(sorted(values[2]))
        self.months = tuple(sorted(values[3]))
        self.weekdays = tuple(sorted({day % 7 for day in values[4]}))
        # The day rule distinguishes a field that is exactly "*" from one that merely covers everything.
        self._dom_restricted = parts[2] != "*"
        self._dow_restricted = parts[4] != "*"
        self._day_set = frozenset(self.days)
        self._weekday_set = frozenset(self.weekdays)
        self._key = (
            self.minutes,
            self.hours,
            self.months,
            tuple(self.matches_day(day, weekday) for day in range(1, 32) for weekday in range(7)),
        )

    def matches_day(self, day, weekday):
        """Whether a calendar day (1-31, weekday 0-6 with Sunday = 0) is a fire day."""
        day_ok = day in self._day_set
        weekday_ok = weekday in self._weekday_set
        if self._dom_restricted and self._dow_restricted:
            return day_ok or weekday_ok
        if self._dom_restricted:
            return day_ok
        if self._dow_restricted:
            return weekday_ok
        return True

    def __eq__(self, other):
        if not isinstance(other, Cron):
            return NotImplemented
        return self._key == other._key

    def __hash__(self):
        return hash(self._key)

    def __str__(self):
        return self._source

    def __repr__(self):
        return f"Cron({self._source!r})"
