"""Parsing and expansion of cron expressions."""

import re

__all__ = ["Cron", "CronError"]


class CronError(ValueError):
    """Raised for an invalid cron expression or a search that cannot succeed."""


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
        ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], start=1
    )
}
_DOW_NAMES = {
    name: number
    for number, name in enumerate(["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"])
}

# (name used in messages, smallest value, largest value, name table or None)
_FIELDS = (
    ("minute", 0, 59, None),
    ("hour", 0, 23, None),
    ("day of month", 1, 31, None),
    ("month", 1, 12, _MONTH_NAMES),
    ("day of week", 0, 7, _DOW_NAMES),
)
_DOW_INDEX = 4

# Largest possible day count per month index (February counts leap years).
_MAX_DAYS = (0, 31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)

_SEPARATOR_RE = re.compile(r"[ \t]+")
_ITEM_RE = re.compile(r"(\*|[^-/]+)(?:-([^-/]+))?(?:/([^-/]+))?")
_NUMBER_RE = re.compile(r"[0-9]+")
_NAME_RE = re.compile(r"[A-Za-z]{3}")
_SATURATED = 10**9  # any number this large is out of every range (and every step)


def _to_int(digits):
    stripped = digits.lstrip("0") or "0"
    return int(stripped) if len(stripped) <= 9 else _SATURATED


def _parse_value(token, field, lo, hi, names, text):
    if _NUMBER_RE.fullmatch(token):
        value = _to_int(token)
    elif names is not None and _NAME_RE.fullmatch(token) and token.upper() in names:
        value = names[token.upper()]
    else:
        raise CronError(f"invalid {field} field {text!r}: {token!r} is not a valid value")
    if not lo <= value <= hi:
        raise CronError(f"invalid {field} field {text!r}: {token!r} is out of range {lo}-{hi}")
    return value


def _parse_item(item, text, field, lo, hi, names, is_dow):
    match = _ITEM_RE.fullmatch(item)
    if match is None:
        raise CronError(f"invalid {field} field {text!r}: malformed item {item!r}")
    base, end, step_text = match.groups()

    step = 1
    if step_text is not None:
        if not _NUMBER_RE.fullmatch(step_text):
            raise CronError(f"invalid {field} field {text!r}: step {step_text!r} is not a number")
        step = _to_int(step_text)
        if step < 1:
            raise CronError(f"invalid {field} field {text!r}: step must be at least 1")

    if base == "*":
        if end is not None:
            raise CronError(f"invalid {field} field {text!r}: '*' cannot start a range")
        start = lo
        # A lone '*' in day of week means Sunday to Saturday; 7 would only repeat Sunday.
        stop = 6 if is_dow else hi
    else:
        start = _parse_value(base, field, lo, hi, names, text)
        if end is not None:
            stop = _parse_value(end, field, lo, hi, names, text)
            if start > stop:
                raise CronError(f"invalid {field} field {text!r}: range {base}-{end} is reversed")
        elif step_text is not None:
            stop = hi  # N/S means N-<field maximum>/S
        else:
            stop = start
    return range(start, stop + 1, step)


def _parse_field(text, index):
    field, lo, hi, names = _FIELDS[index]
    is_dow = index == _DOW_INDEX
    values = set()
    for item in text.split(","):
        if not item:
            raise CronError(f"invalid {field} field {text!r}: empty list item")
        values.update(_parse_item(item, text, field, lo, hi, names, is_dow))
    return values


def _day_table(days, weekdays, dom_star, dow_star):
    """Return the (day of month, weekday) pairs on which a cron expression fires.

    Weekdays use 0-6 with Sunday = 0. Classic cron rule: when both day fields are
    restricted, either one matching is enough; a field that is exactly '*' is ignored.
    """
    day_set = set(days)
    weekday_set = set(weekdays)
    pairs = set()
    for day in range(1, 32):
        for weekday in range(7):
            if dom_star and dow_star:
                matches = True
            elif dom_star:
                matches = weekday in weekday_set
            elif dow_star:
                matches = day in day_set
            else:
                matches = day in day_set or weekday in weekday_set
            if matches:
                pairs.add((day, weekday))
    return frozenset(pairs)


class Cron:
    """A parsed cron expression.

    Equal expressions (same fire times for every calendar day) compare equal and hash equal.
    """

    __slots__ = (
        "_text",
        "_minutes",
        "_hours",
        "_days",
        "_months",
        "_weekdays",
        "_matching_days",
        "_can_fire",
    )

    def __init__(self, expr):
        if not isinstance(expr, str):
            raise CronError(f"cron expression must be a str, not {type(expr).__name__}")
        text = expr.strip()
        self._text = text

        body = text
        if text.startswith("@"):
            body = _MACROS.get(text.lower())
            if body is None:
                raise CronError(f"unknown macro {text!r}")

        raw = _SEPARATOR_RE.split(body) if body else []
        if len(raw) != 5:
            raise CronError(f"expected 5 fields, got {len(raw)}")

        minutes, hours, days, months, dow = (_parse_field(raw[i], i) for i in range(5))
        self._minutes = tuple(sorted(minutes))
        self._hours = tuple(sorted(hours))
        self._days = tuple(sorted(days))
        self._months = tuple(sorted(months))
        self._weekdays = tuple(sorted({value % 7 for value in dow}))
        self._matching_days = _day_table(
            self._days, self._weekdays, raw[2] == "*", raw[4] == "*"
        )
        self._can_fire = any(
            (day, weekday) in self._matching_days
            for month in self._months
            for day in range(1, _MAX_DAYS[month] + 1)
            for weekday in range(7)
        )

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

    def _key(self):
        return (self._minutes, self._hours, self._months, self._matching_days)

    def __eq__(self, other):
        if not isinstance(other, Cron):
            return NotImplemented
        return self._key() == other._key()

    def __hash__(self):
        return hash(self._key())

    def __str__(self):
        return self._text

    def __repr__(self):
        return f"Cron({self._text!r})"
