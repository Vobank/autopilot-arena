"""Cron expression parsing and day matching."""

import re
from datetime import date

_DIGITS = re.compile(r"[0-9]+")

MONTH_NAMES = {n: i for i, n in enumerate(
    "jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
DAY_NAMES = {n: i for i, n in enumerate("sun mon tue wed thu fri sat".split())}

# name, lowest, highest, names
_FIELDS = (
    ("minute", 0, 59, None),
    ("hour", 0, 23, None),
    ("day of month", 1, 31, None),
    ("month", 1, 12, MONTH_NAMES),
    ("day of week", 0, 7, DAY_NAMES),
)

MACROS = {
    "@yearly": "0 0 1 1 *", "@annually": "0 0 1 1 *", "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0", "@daily": "0 0 * * *", "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}


class CronError(ValueError):
    """Invalid cron expression, or a search that cannot produce a result."""


def _parse_field(text, spec):
    name, lo, hi, names = spec
    is_dow = name == "day of week"

    def value(tok):
        if _DIGITS.fullmatch(tok):
            n = int(tok) if len(tok) <= 20 else 10**20
        elif names and tok.lower() in names:
            n = names[tok.lower()]
        else:
            raise CronError(f"invalid value {tok!r} in {name} field")
        if not lo <= n <= hi:
            raise CronError(f"{name} value {n} out of range {lo}-{hi}")
        return n

    out = set()
    for item in text.split(","):
        if not item:
            raise CronError(f"empty item in {name} field")
        base, sep, step_txt = item.partition("/")
        step = 1
        if sep:
            if (not _DIGITS.fullmatch(step_txt) or len(step_txt) > 20
                    or int(step_txt) < 1):
                raise CronError(f"invalid step {step_txt!r} in {name} field")
            step = int(step_txt)
        if base == "*":
            a, b = lo, (6 if is_dow else hi)
        elif "-" in base:
            parts = base.split("-")
            if len(parts) != 2:
                raise CronError(f"invalid range {base!r} in {name} field")
            a, b = value(parts[0]), value(parts[1])
            if a > b:
                raise CronError(f"reversed range {base!r} in {name} field")
        else:
            a = value(base)
            b = hi if sep else a
        out.update(range(a, b + 1, step))
    if is_dow:
        out = {v % 7 for v in out}
    return tuple(sorted(out))


class Cron:
    """A parsed five-field cron expression."""

    def __init__(self, expr):
        if not isinstance(expr, str):
            raise CronError("expression must be a string")
        text = expr.strip()
        self._text = text
        full = MACROS.get(text.lower()) if text.startswith("@") else None
        if text.startswith("@") and full is None:
            raise CronError(f"unknown macro {text!r}")
        fields = re.split(r"[ \t]+", full or text)
        if len(fields) != 5:
            raise CronError(f"expected 5 fields, got {len(fields)}")
        parsed = [_parse_field(f, s) for f, s in zip(fields, _FIELDS)]
        (self.minutes, self.hours, self.days, self.months, self.weekdays) = parsed
        self._dom_star = fields[2] == "*"
        self._dow_star = fields[4] == "*"
        self._days = frozenset(self.days)
        self._weekdays = frozenset(self.weekdays)
        self._key = None

    def day_matches(self, dom, weekday):
        """Classic cron day rule; weekday is 0-6 with Sunday = 0."""
        dom_ok = dom in self._days
        dow_ok = weekday in self._weekdays
        if self._dom_star:
            return dow_ok if not self._dow_star else True
        if self._dow_star:
            return dom_ok
        return dom_ok or dow_ok

    def date_matches(self, y, m, d):
        return m in self.months and self.day_matches(
            d, (date(y, m, d).weekday() + 1) % 7)

    def can_fire(self):
        """False if no calendar date can ever match (e.g. Feb 30)."""
        if self._dom_star or not self._dow_star:
            return True  # weekday rule decides, or either-rule: always reachable
        longest = {2: 29, 4: 30, 6: 30, 9: 30, 11: 30}
        return any(min(self.days) <= longest.get(m, 31) for m in self.months)

    def _equality_key(self):
        if self._key is None:
            table = frozenset((d, w) for d in range(1, 32) for w in range(7)
                              if self.day_matches(d, w))
            self._key = (self.minutes, self.hours, self.months, table)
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
