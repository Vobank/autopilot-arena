"""Parsing of cron expressions into their expanded field values."""

import re

__all__ = ["Cron", "CronError"]


class CronError(ValueError):
    """Raised for invalid cron expressions and for searches that cannot succeed."""


_MONTH_NAMES = {
    name: number
    for number, name in enumerate(
        ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"),
        start=1,
    )
}
_WEEKDAY_NAMES = {
    name: number
    for number, name in enumerate(("SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"))
}

# Field name, lowest and highest value, accepted names, and the value a lone "*" stops at.
# A lone "*" in the day-of-week field means 0-6, so 7 (Sunday) is only reachable explicitly.
_FIELD_SPECS = (
    ("minute", 0, 59, {}, 59),
    ("hour", 0, 23, {}, 23),
    ("day of month", 1, 31, {}, 31),
    ("month", 1, 12, _MONTH_NAMES, 12),
    ("day of week", 0, 7, _WEEKDAY_NAMES, 6),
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

# Longest possible month, indexed by month number (February allows the leap day).
_MAX_DAY = (0, 31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)

_SEPARATORS = re.compile(r"[ \t]+")
_NUMBER = re.compile(r"[0-9]+")
_NAME = re.compile(r"[A-Za-z]{3}")


def _fail(field, detail):
    return CronError(f"invalid {field} field: {detail}")


def _parse_value(field, text, low, high, names):
    if _NUMBER.fullmatch(text):
        value = int(text)
        if not low <= value <= high:
            raise _fail(field, f"{value} is out of range {low}-{high}")
        return value
    if _NAME.fullmatch(text) and text.upper() in names:
        return names[text.upper()]
    raise _fail(field, f"invalid value {text!r}")


def _parse_item(field, item, low, high, names, star_high):
    if not item:
        raise _fail(field, "empty list item")
    body, slash, step_text = item.partition("/")
    step = 1
    if slash:
        if not _NUMBER.fullmatch(step_text):
            raise _fail(field, f"invalid step {step_text!r}")
        step = int(step_text)
        if step < 1:
            raise _fail(field, "step must be at least 1")
    if body == "*":
        first, last = low, star_high
    elif "-" in body:
        left, _, right = body.partition("-")
        first = _parse_value(field, left, low, high, names)
        last = _parse_value(field, right, low, high, names)
        if first > last:
            raise _fail(field, f"range {body!r} runs backwards")
    else:
        first = _parse_value(field, body, low, high, names)
        last = high if slash else first
    return range(first, last + 1, step)


def _parse_field(spec, text):
    field, low, high, names, star_high = spec
    values = set()
    for item in text.split(","):
        values.update(_parse_item(field, item, low, high, names, star_high))
    return tuple(sorted(values))


class Cron:
    """A parsed cron expression.

    ``minutes``, ``hours``, ``days`` (day of month), ``months`` and ``weekdays``
    (Sunday = 0) hold the expanded values as sorted tuples. Two instances are equal
    when they fire on exactly the same minutes.
    """

    __slots__ = (
        "_text",
        "minutes",
        "hours",
        "days",
        "months",
        "weekdays",
        "_dom_restricted",
        "_dow_restricted",
        "_minute_set",
        "_hour_set",
        "_dom_set",
        "_month_set",
        "_dow_set",
        "_satisfiable",
        "_key",
    )

    def __init__(self, expr):
        if not isinstance(expr, str):
            raise TypeError(f"cron expression must be a str, not {type(expr).__name__}")
        text = expr.strip()
        if text.startswith("@"):
            macro = _MACROS.get(text.lower())
            if macro is None:
                raise CronError(f"unknown macro {text!r}")
            raw_fields = macro.split()
        else:
            raw_fields = _SEPARATORS.split(text)
        if len(raw_fields) != 5:
            raise CronError(f"expected 5 fields, got {len(raw_fields)}: {text!r}")

        minute, hour, dom, month, dow = (
            _parse_field(spec, raw) for spec, raw in zip(_FIELD_SPECS, raw_fields)
        )
        self._text = text
        self.minutes = minute
        self.hours = hour
        self.days = dom
        self.months = month
        self.weekdays = tuple(sorted({value % 7 for value in dow}))
        self._dom_restricted = raw_fields[2] != "*"
        self._dow_restricted = raw_fields[4] != "*"

        self._minute_set = frozenset(self.minutes)
        self._hour_set = frozenset(self.hours)
        self._dom_set = frozenset(self.days)
        self._month_set = frozenset(self.months)
        self._dow_set = frozenset(self.weekdays)

        # A search can only fail when the day rule is AND-ed with the month and
        # day-of-month fields and no real date satisfies both (e.g. "0 0 30 2 *").
        if self._dom_restricted and self._dow_restricted:
            self._satisfiable = True
        else:
            self._satisfiable = any(
                day <= _MAX_DAY[m] for m in self.months for day in self.days
            )

        # Two expressions are equal when they agree on every (day of month, weekday)
        # pair, together with their minutes, hours and months.
        day_table = tuple(
            self._day_matches(day, weekday) for day in range(1, 32) for weekday in range(7)
        )
        self._key = (self.minutes, self.hours, self.months, day_table)

    def _day_matches(self, day, weekday):
        """Apply the classic day rule. ``weekday`` uses Sunday = 0."""
        in_dom = day in self._dom_set
        in_dow = weekday in self._dow_set
        if self._dom_restricted and self._dow_restricted:
            return in_dom or in_dow
        return in_dom and in_dow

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
