"""Cron expression parsing and day-matching rules."""
import calendar
import re

_SEP = re.compile(r"[ \t]+")
_NUM = re.compile(r"[0-9]+")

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
    "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split(), 1)}
_DAYS = {n: i for i, n in enumerate("SUN MON TUE WED THU FRI SAT".split())}

# name, low, high, names
_FIELDS = (
    ("minute", 0, 59, None),
    ("hour", 0, 23, None),
    ("day of month", 1, 31, None),
    ("month", 1, 12, _MONTHS),
    ("day of week", 0, 7, _DAYS),
)


class CronError(ValueError):
    """Invalid cron expression, or a search that cannot succeed."""


def _value(tok, name, lo, hi, names):
    if _NUM.fullmatch(tok):
        v = int(tok)
    elif names and tok.upper() in names and tok.isascii():
        v = names[tok.upper()]
    else:
        raise CronError(f"invalid value {tok!r} in {name} field")
    if not lo <= v <= hi:
        raise CronError(f"{name} value {v} out of range {lo}-{hi}")
    return v


def _parse_field(text, name, lo, hi, names):
    out = set()
    for item in text.split(","):
        base, slash, step_s = item.partition("/")
        if slash:
            if not _NUM.fullmatch(step_s) or int(step_s) < 1:
                raise CronError(f"invalid step {step_s!r} in {name} field")
            step = int(step_s)
        else:
            step = 1
        if base == "*":
            a, b = lo, (6 if name == "day of week" else hi)
        elif "-" in base:
            left, _, right = base.partition("-")
            a = _value(left, name, lo, hi, names)
            b = _value(right, name, lo, hi, names)
            if a > b:
                raise CronError(f"descending range {base!r} in {name} field")
        else:
            a = _value(base, name, lo, hi, names)
            b = hi if slash else a
        out.update(range(a, b + 1, step))
    if name == "day of week":
        out = {v % 7 for v in out}
    return tuple(sorted(out))


class Cron:
    """A parsed five-field cron expression."""

    def __init__(self, expr):
        if not isinstance(expr, str):
            raise CronError("expression must be a string")
        self._expr = expr.strip()
        text = self._expr
        if text.startswith("@"):
            try:
                text = _MACROS[text.lower()]
            except KeyError:
                raise CronError(f"unknown macro {text!r}") from None
        parts = _SEP.split(text)
        if len(parts) != 5:
            raise CronError(f"expected 5 fields, got {len(parts)}")
        vals = [_parse_field(p, *f) for p, f in zip(parts, _FIELDS)]
        self.minutes, self.hours, self.days, self.months, self.weekdays = vals
        self._dom_star = parts[2] == "*"
        self._dow_star = parts[4] == "*"
        self._month_cache = {}
        self._key = None

    def day_matches(self, year, month, day):
        dow = (calendar.weekday(year, month, day) + 1) % 7
        return self._matches(day, dow)

    def _matches(self, day, dow):
        in_dom = day in self.days
        in_dow = dow in self.weekdays
        if self._dom_star and self._dow_star:
            return True
        if self._dom_star:
            return in_dow
        if self._dow_star:
            return in_dom
        return in_dom or in_dow

    def month_days(self, year, month):
        """Sorted matching days of the month (cached)."""
        key = (year, month)
        days = self._month_cache.get(key)
        if days is None:
            n = calendar.monthrange(year, month)[1]
            days = tuple(d for d in range(1, n + 1)
                         if self.day_matches(year, month, d))
            self._month_cache[key] = days
        return days

    def can_fire(self):
        """False if no date can ever match (e.g. Feb 30)."""
        if not self._dow_star or self._dom_star:
            return True  # weekdays is never empty
        longest = {2: 29, 4: 30, 6: 30, 9: 30, 11: 30}
        return any(d <= longest.get(m, 31)
                   for m in self.months for d in self.days)

    def _equality_key(self):
        if self._key is None:
            grid = tuple(self._matches(d, w)
                         for d in range(1, 32) for w in range(7))
            self._key = (self.minutes, self.hours, self.months, grid)
        return self._key

    def __eq__(self, other):
        if not isinstance(other, Cron):
            return NotImplemented
        return self._equality_key() == other._equality_key()

    def __hash__(self):
        return hash(self._equality_key())

    def __str__(self):
        return self._expr

    def __repr__(self):
        return f"Cron({self._expr!r})"
