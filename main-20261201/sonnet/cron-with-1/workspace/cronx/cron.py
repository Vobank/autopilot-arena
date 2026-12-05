"""Cron expression parsing."""

import re

from ._errors import CronError

_MACROS = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}

_MONTHS = {n: i for i, n in enumerate(
    "jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
_DAYS = {n: i for i, n in enumerate("sun mon tue wed thu fri sat".split())}

# name, min, max, symbolic names
_FIELDS = (
    ("minute", 0, 59, {}),
    ("hour", 0, 23, {}),
    ("day of month", 1, 31, {}),
    ("month", 1, 12, _MONTHS),
    ("day of week", 0, 7, _DAYS),
)

_DIGITS = re.compile(r"[0-9]+\Z")
_SEPARATOR = re.compile(r"[ \t]+")
_MAX_DAYS = (31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


def _value(text, field, lo, hi, names):
    if _DIGITS.match(text):
        n = int(text)
        if not lo <= n <= hi:
            raise CronError(f"{field}: value {n} out of range {lo}-{hi}")
        return n
    if text.lower() in names:
        return names[text.lower()]
    raise CronError(f"{field}: invalid value {text!r}")


def _parse_field(text, index):
    field, lo, hi, names = _FIELDS[index]
    values = set()
    for item in text.split(","):
        if not item:
            raise CronError(f"{field}: empty list item in {text!r}")
        base, slash, step_text = item.partition("/")
        step = 1
        if slash:
            if not _DIGITS.match(step_text) or int(step_text) < 1:
                raise CronError(f"{field}: invalid step in {item!r}")
            step = int(step_text)
        if base == "*":
            start, stop = lo, (6 if index == 4 else hi)
        else:
            parts = base.split("-")
            if len(parts) > 2:
                raise CronError(f"{field}: invalid range {base!r}")
            start = _value(parts[0], field, lo, hi, names)
            if len(parts) == 2:
                stop = _value(parts[1], field, lo, hi, names)
                if start > stop:
                    raise CronError(f"{field}: range {base!r} is reversed")
            else:
                stop = hi if slash else start
        values.update(range(start, stop + 1, step))
    if index == 4:
        values = {v % 7 for v in values}
    return tuple(sorted(values))


class Cron:
    """A parsed five-field cron expression."""

    def __init__(self, expr):
        if not isinstance(expr, str):
            raise CronError("expression must be a string")
        text = expr.strip()
        if text.startswith("@"):
            if text.lower() not in _MACROS:
                raise CronError(f"unknown macro {text!r}")
            fields = _MACROS[text.lower()].split()
        else:
            fields = _SEPARATOR.split(text)
            if len(fields) != 5:
                raise CronError(
                    f"expected 5 fields, got {len(fields)} in {text!r}")
        self._text = text
        parsed = [_parse_field(f, i) for i, f in enumerate(fields)]
        self.minutes, self.hours, self.days, self.months, self.weekdays = parsed
        self._dom_star = fields[2] == "*"
        self._dow_star = fields[4] == "*"
        self._day_set = frozenset(self.days)
        self._weekday_set = frozenset(self.weekdays)
        self._key = None

    def day_matches(self, day, weekday):
        """Whether day-of-month `day` falling on `weekday` (Sun=0) matches."""
        by_dom = day in self._day_set
        by_dow = weekday in self._weekday_set
        if self._dom_star:
            return by_dow or self._dow_star
        if self._dow_star:
            return by_dom
        return by_dom or by_dow

    def never_fires(self):
        """True when no month/day combination of any year can match."""
        if self._dom_star or not self._dow_star:
            return False
        return not any(d <= _MAX_DAYS[m - 1]
                       for m in self.months for d in self.days)

    def _equality_key(self):
        if self._key is None:
            days = frozenset((d, w) for d in range(1, 32) for w in range(7)
                             if self.day_matches(d, w))
            self._key = (self.minutes, self.hours, self.months, days)
        return self._key

    def __eq__(self, other):
        if not isinstance(other, Cron):
            return NotImplemented
        return self._equality_key() == other._equality_key()

    def __hash__(self):
        return hash(self._equality_key())

    def __str__(self):
        return self._text

    def __repr__(self):
        return f"Cron({self._text!r})"
