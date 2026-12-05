"""Parsing and searching of five-field cron expressions."""
import calendar
import re
from datetime import datetime, timedelta

__all__ = ["Cron", "CronError", "next_fire", "prev_fire", "fires_between"]


class CronError(ValueError):
    """Invalid cron expression, or a search that cannot succeed."""


_MACROS = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}
_MONTH_NAMES = {n: i for i, n in enumerate(
    "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split(), 1)}
_DAY_NAMES = {n: i for i, n in enumerate("SUN MON TUE WED THU FRI SAT".split())}

# (label, min, max, names)
_FIELDS = (
    ("minute", 0, 59, {}),
    ("hour", 0, 23, {}),
    ("day of month", 1, 31, {}),
    ("month", 1, 12, _MONTH_NAMES),
    ("day of week", 0, 7, _DAY_NAMES),
)
_TOKEN = re.compile(r"[0-9]+|[A-Za-z]{3}")
_DIGITS = re.compile(r"[0-9]+")
_SEPARATOR = re.compile(r"[ \t]+")
_MAX_DAYS = {m: calendar.mdays[m] + (m == 2) for m in range(1, 13)}


def _parse_field(text, label, lo, hi, names):
    """Return (set of values, is_exactly_star). Day-of-week 7 is kept as 7."""

    def number(tok):
        if not _TOKEN.fullmatch(tok):
            raise CronError(f"invalid value {tok!r} in {label} field")
        if tok[0].isdigit():
            val = int(tok)
        elif tok.upper() in names:
            val = names[tok.upper()]
        else:
            raise CronError(f"invalid name {tok!r} in {label} field")
        if not lo <= val <= hi:
            raise CronError(f"value {val} out of range in {label} field")
        return val

    values = set()
    for item in text.split(","):
        base, slash, step_text = item.partition("/")
        step = 1
        if slash:
            if not _DIGITS.fullmatch(step_text) or int(step_text) < 1:
                raise CronError(f"invalid step {step_text!r} in {label} field")
            step = int(step_text)
        if base == "*":
            start, end = lo, (6 if label == "day of week" else hi)
        elif "-" in base:
            a, _, b = base.partition("-")
            start, end = number(a), number(b)
            if start > end:
                raise CronError(f"descending range {base!r} in {label} field")
        else:
            start = number(base)
            end = hi if slash else start
        values.update(range(start, end + 1, step))
    return values, text == "*"


class Cron:
    """A parsed cron expression."""

    def __init__(self, expr):
        if not isinstance(expr, str):
            raise CronError("cron expression must be a string")
        self._expr = expr.strip()
        body = self._expr
        if body.startswith("@"):
            body = _MACROS.get(body.lower())
            if body is None:
                raise CronError(f"unknown macro {self._expr!r}")
        parts = _SEPARATOR.split(body)
        if len(parts) != 5:
            raise CronError(f"expected 5 fields, got {len(parts)}")
        parsed = [_parse_field(p, *f) for p, f in zip(parts, _FIELDS)]
        self.minutes = tuple(sorted(parsed[0][0]))
        self.hours = tuple(sorted(parsed[1][0]))
        self.days = tuple(sorted(parsed[2][0]))
        self.months = tuple(sorted(parsed[3][0]))
        self.weekdays = tuple(sorted({v % 7 for v in parsed[4][0]}))
        self._dom_star = parsed[2][1]
        self._dow_star = parsed[4][1]
        self._day_set = frozenset(
            (d, w) for d in range(1, 32) for w in range(7) if self._day_matches(d, w))

    def _day_matches(self, day, weekday):
        in_dom = day in self.days
        in_dow = weekday in self.weekdays
        if self._dom_star and self._dow_star:
            return True
        if self._dom_star:
            return in_dow
        if self._dow_star:
            return in_dom
        return in_dom or in_dow

    def _month_days(self, year, month):
        """Matching days of a month, ascending."""
        first = calendar.weekday(year, month, 1)  # Monday = 0
        count = calendar.monthrange(year, month)[1]
        return [d for d in range(1, count + 1)
                if (d, (first + d) % 7) in self._day_set]  # Sunday = 0

    def _can_fire(self):
        """True if some selected month has a matching day (Feb has 29 days)."""
        return any(d <= _MAX_DAYS[m] for m in self.months for d, _ in self._day_set)

    def __str__(self):
        return self._expr

    def __repr__(self):
        return f"Cron({self._expr!r})"

    def _key(self):
        return (self.minutes, self.hours, self.months, self._day_set)

    def __eq__(self, other):
        return isinstance(other, Cron) and self._key() == other._key()

    def __hash__(self):
        return hash(self._key())

    # -- searching ---------------------------------------------------------

    def _next_from(self, t):
        """First fire time >= t (t has whole minutes)."""
        if not self._can_fire():
            raise CronError("expression never fires")
        for year in range(t.year, 10000):
            for month in self.months:
                if (year, month) < (t.year, t.month):
                    continue
                for day in self._month_days(year, month):
                    if (year, month, day) < (t.year, t.month, t.day):
                        continue
                    if (year, month, day) == (t.year, t.month, t.day):
                        found = _time_at_or_after(self, t.hour, t.minute)
                    else:
                        found = (self.hours[0], self.minutes[0])
                    if found:
                        return datetime(year, month, day, *found)
        raise CronError("no fire time before year 9999")

    def _prev_from(self, t):
        """Last fire time <= t (t has whole minutes)."""
        if not self._can_fire():
            raise CronError("expression never fires")
        for year in range(t.year, 0, -1):
            for month in reversed(self.months):
                if (year, month) > (t.year, t.month):
                    continue
                for day in reversed(self._month_days(year, month)):
                    if (year, month, day) > (t.year, t.month, t.day):
                        continue
                    if (year, month, day) == (t.year, t.month, t.day):
                        found = _time_at_or_before(self, t.hour, t.minute)
                    else:
                        found = (self.hours[-1], self.minutes[-1])
                    if found:
                        return datetime(year, month, day, *found)
        raise CronError("no fire time after year 1")


def _time_at_or_after(cron, hour, minute):
    for h in cron.hours:
        if h > hour:
            return h, cron.minutes[0]
        if h == hour:
            for m in cron.minutes:
                if m >= minute:
                    return h, m
    return None


def _time_at_or_before(cron, hour, minute):
    for h in reversed(cron.hours):
        if h < hour:
            return h, cron.minutes[-1]
        if h == hour:
            for m in reversed(cron.minutes):
                if m <= minute:
                    return h, m
    return None


def _coerce(expr):
    return expr if isinstance(expr, Cron) else Cron(expr)


def _floor(t):
    return t.replace(second=0, microsecond=0)


def _plus_minutes(t, n):
    try:
        return t + timedelta(minutes=n)
    except OverflowError:
        raise CronError("search left the datetime range") from None


def next_fire(expr, after):
    """First fire time strictly later than `after`."""
    return _coerce(expr)._next_from(_plus_minutes(_floor(after), 1))


def prev_fire(expr, before):
    """Last fire time strictly earlier than `before`."""
    cron = _coerce(expr)
    t = _floor(before)
    if t == before:
        t = _plus_minutes(t, -1)
    return cron._prev_from(t)


def fires_between(expr, start, end):
    """All fire times t with start <= t < end, ascending."""
    cron = _coerce(expr)
    if end < start:
        raise ValueError("end must not be before start")
    result = []
    t = _floor(start)
    if t < start:
        t = _plus_minutes(t, 1)
    while t < end:
        try:
            t = cron._next_from(t)
            if t >= end:
                break
            result.append(t)
            t = _plus_minutes(t, 1)
        except CronError:
            break
    return result
