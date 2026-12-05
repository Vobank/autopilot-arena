"""Parsing of cron expressions into the :class:`Cron` value object."""

import re

from .errors import CronError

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
_WEEKDAYS = {n: i for i, n in enumerate(
    "sun mon tue wed thu fri sat".split())}

# (name, lowest, highest, names)
_FIELDS = (
    ("minute", 0, 59, {}),
    ("hour", 0, 23, {}),
    ("day of month", 1, 31, {}),
    ("month", 1, 12, _MONTHS),
    ("day of week", 0, 7, _WEEKDAYS),
)

_DIGITS = re.compile(r"[0-9]+")
_NAME = re.compile(r"[A-Za-z]{3}")
_SEPARATOR = re.compile(r"[ \t]+")


def _parse_value(token, field):
    name, lo, hi, names = field
    if _DIGITS.fullmatch(token):
        value = int(token) if len(token) <= 10 else hi + 1
        if not lo <= value <= hi:
            raise CronError(f"{name}: value {token!r} out of range {lo}-{hi}")
        return value
    if _NAME.fullmatch(token) and token.lower() in names:
        return names[token.lower()]
    raise CronError(f"{name}: invalid value {token!r}")


def _parse_field(text, field):
    """Expand one field to the set of values it denotes (day of week: 0-7)."""
    name, lo, hi, _ = field
    values = set()
    for item in text.split(","):
        if not item:
            raise CronError(f"{name}: empty item in {text!r}")
        base, slash, step_text = item.partition("/")
        step = 1
        if slash:
            if not _DIGITS.fullmatch(step_text):
                raise CronError(f"{name}: invalid step in {item!r}")
            step = int(step_text) if len(step_text) <= 10 else hi + 1
            if step < 1:
                raise CronError(f"{name}: step must be at least 1 in {item!r}")
        if base == "*":
            start, stop = lo, (6 if name == "day of week" else hi)
        elif "-" in base:
            first, _, last = base.partition("-")
            start, stop = _parse_value(first, field), _parse_value(last, field)
            if start > stop:
                raise CronError(f"{name}: reversed range {base!r}")
        else:
            start = _parse_value(base, field)
            stop = hi if slash else start
        values.update(range(start, stop + 1, step))
    return values


def _day_matches(dom_any, dow_any, in_dom, in_dow):
    """The classic day rule for one day."""
    if dom_any and dow_any:
        return True
    if dom_any:
        return in_dow
    if dow_any:
        return in_dom
    return in_dom or in_dow


class Cron:
    """A parsed cron expression."""

    __slots__ = ("_text", "minutes", "hours", "days", "months", "weekdays",
                 "_day_table", "_times", "_key")

    def __init__(self, expr):
        if not isinstance(expr, str):
            raise CronError("expression must be a string")
        text = expr.strip()
        fields_text = text
        if text.startswith("@"):
            fields_text = _MACROS.get(text.lower())
            if fields_text is None:
                raise CronError(f"unknown macro {text!r}")
        parts = _SEPARATOR.split(fields_text)
        if len(parts) != 5:
            raise CronError(f"expected 5 fields, got {len(parts)}")
        sets = [_parse_field(p, f) for p, f in zip(parts, _FIELDS)]
        self._text = text
        self.minutes, self.hours, self.days, self.months = (
            tuple(sorted(s)) for s in sets[:4])
        self.weekdays = tuple(sorted({v % 7 for v in sets[4]}))
        dom_any, dow_any = parts[2] == "*", parts[4] == "*"
        dom, dow = set(self.days), set(self.weekdays)
        # _day_table[d][w]: does day-of-month d falling on weekday w match?
        self._day_table = tuple(
            tuple(_day_matches(dom_any, dow_any, d in dom, w in dow)
                  for w in range(7))
            for d in range(32))
        self._times = tuple((h, m) for h in self.hours for m in self.minutes)
        self._key = (self.minutes, self.hours, self.months,
                     self._day_table[1:])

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

    def can_fire(self):
        """True if some real calendar date matches (e.g. not 30 February)."""
        limits = {2: 29, 4: 30, 6: 30, 9: 30, 11: 30}
        return any(
            any(self._day_table[d])
            for m in self.months for d in range(1, limits.get(m, 31) + 1))
