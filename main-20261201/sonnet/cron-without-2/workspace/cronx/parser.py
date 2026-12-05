"""Parsing of cron expressions into expanded value sets."""

import re


class CronError(ValueError):
    """Raised for invalid expressions and for searches that cannot succeed."""


_MONTHS = {n: i for i, n in enumerate(
    "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split(), 1)}
_DAYS = {n: i for i, n in enumerate("SUN MON TUE WED THU FRI SAT".split())}

# (field name, min, max, names)
_FIELDS = (
    ("minute", 0, 59, {}),
    ("hour", 0, 23, {}),
    ("day of month", 1, 31, {}),
    ("month", 1, 12, _MONTHS),
    ("day of week", 0, 7, _DAYS),
)

_MACROS = {
    "@yearly": "0 0 1 1 *", "@annually": "0 0 1 1 *", "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0", "@daily": "0 0 * * *", "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}

_SEP = re.compile(r"[ \t]+")
_DIGITS = re.compile(r"[0-9]+")


def _number(text, name, lo, hi, names):
    if _DIGITS.fullmatch(text):
        value = int(text)
    elif text.upper() in names:
        value = names[text.upper()]
    else:
        raise CronError(f"invalid value {text!r} in {name} field")
    if not lo <= value <= hi:
        raise CronError(f"value {value} out of range {lo}-{hi} in {name} field")
    return value


def _parse_field(text, spec):
    name, lo, hi, names = spec
    values = set()
    for item in text.split(","):
        parts = item.split("/")
        if len(parts) > 2:
            raise CronError(f"invalid item {item!r} in {name} field")
        base = parts[0]
        step = None
        if len(parts) == 2:
            if not _DIGITS.fullmatch(parts[1]) or int(parts[1]) < 1:
                raise CronError(f"invalid step in {name} field: {item!r}")
            step = int(parts[1])
        if base == "*":
            start, end = lo, hi
            if name == "day of week" and text == "*":
                end = 6
        else:
            bounds = base.split("-")
            if len(bounds) > 2:
                raise CronError(f"invalid range {base!r} in {name} field")
            start = _number(bounds[0], name, lo, hi, names)
            if len(bounds) == 2:
                end = _number(bounds[1], name, lo, hi, names)
                if start > end:
                    raise CronError(f"descending range {base!r} in {name} field")
            else:
                end = hi if step is not None else start
        values.update(range(start, end + 1, step or 1))
    if name == "day of week":
        values = {v % 7 for v in values}
    return tuple(sorted(values))


class Cron:
    """A parsed five-field cron expression."""

    def __init__(self, expr):
        if not isinstance(expr, str):
            raise CronError("expression must be a string")
        self._expr = expr.strip()
        body = self._expr
        if body.startswith("@"):
            try:
                body = _MACROS[body.lower()]
            except KeyError:
                raise CronError(f"unknown macro {self._expr!r}") from None
        fields = _SEP.split(body)
        if len(fields) != 5:
            raise CronError(f"expected 5 fields, got {len(fields)}")
        parsed = [_parse_field(f, s) for f, s in zip(fields, _FIELDS)]
        self.minutes, self.hours, self.days, self.months, self.weekdays = parsed
        self._dom_any = fields[2] == "*"
        self._dow_any = fields[4] == "*"
        self._dayset = frozenset(self.days)
        self._weekdayset = frozenset(self.weekdays)

    def day_matches(self, day, weekday):
        """Day rule; `weekday` is 0-6 with Sunday = 0."""
        dom = day in self._dayset
        dow = weekday in self._weekdayset
        if self._dom_any:
            return dow
        if self._dow_any:
            return dom
        return dom or dow

    def _key(self):
        matrix = frozenset((d, w) for d in range(1, 32) for w in range(7)
                           if self.day_matches(d, w))
        return self.minutes, self.hours, self.months, matrix

    def __eq__(self, other):
        if not isinstance(other, Cron):
            return NotImplemented
        return self._key() == other._key()

    def __hash__(self):
        return hash(self._key())

    def __str__(self):
        return self._expr

    def __repr__(self):
        return f"Cron({self._expr!r})"
