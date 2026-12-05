import calendar
import re
from bisect import bisect_left, bisect_right
from datetime import date, datetime, timedelta

_MINUTE = timedelta(minutes=1)

MACROS = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}
MONTH_NAMES = {n: i for i, n in enumerate(
    "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split(), 1)}
DAY_NAMES = {n: i for i, n in enumerate("SUN MON TUE WED THU FRI SAT".split())}

# (label, min, max, names)
_FIELDS = [
    ("minute", 0, 59, {}),
    ("hour", 0, 23, {}),
    ("day of month", 1, 31, {}),
    ("month", 1, 12, MONTH_NAMES),
    ("day of week", 0, 7, DAY_NAMES),
]
_NUM = re.compile(r"[0-9]+", re.ASCII)


class CronError(ValueError):
    """Invalid cron expression, or a search that cannot succeed."""


def _value(text, label, lo, hi, names):
    if _NUM.fullmatch(text):
        n = int(text)
    elif text.upper() in names:
        n = names[text.upper()]
    else:
        raise CronError(f"invalid value {text!r} in {label} field")
    if not lo <= n <= hi:
        raise CronError(f"value {n} out of range {lo}-{hi} in {label} field")
    return n


def _parse_field(text, label, lo, hi, names):
    values = set()
    for item in text.split(","):
        base, slash, step_text = item.partition("/")
        step = 1
        if slash:
            if not _NUM.fullmatch(step_text) or int(step_text) < 1:
                raise CronError(f"invalid step {step_text!r} in {label} field")
            step = int(step_text)
        if base == "*":
            start, end = lo, (6 if label == "day of week" else hi)
        elif "-" in base:
            a, _, b = base.partition("-")
            start = _value(a, label, lo, hi, names)
            end = _value(b, label, lo, hi, names)
            if start > end:
                raise CronError(f"descending range {base!r} in {label} field")
        else:
            start = _value(base, label, lo, hi, names)
            end = hi if slash else start
        values.update(range(start, end + 1, step))
    return values


def _days_in_month(year, month):
    return calendar.monthrange(year, month)[1]


class Cron:
    def __init__(self, expr):
        if not isinstance(expr, str):
            raise CronError("expression must be a string")
        self._text = expr.strip()
        text = self._text
        if text.startswith("@"):
            if text.lower() not in MACROS:
                raise CronError(f"unknown macro {text!r}")
            text = MACROS[text.lower()]
        parts = re.split(r"[ \t]+", text)
        if len(parts) != 5:
            raise CronError(f"expected 5 fields, got {len(parts)}")
        sets = [_parse_field(p, *f) for p, f in zip(parts, _FIELDS)]
        self.minutes = tuple(sorted(sets[0]))
        self.hours = tuple(sorted(sets[1]))
        self.days = tuple(sorted(sets[2]))
        self.months = tuple(sorted(sets[3]))
        self.weekdays = tuple(sorted({d % 7 for d in sets[4]}))
        self._dom_star = parts[2] == "*"
        self._dow_star = parts[4] == "*"
        self._grid = tuple(self._day_ok(d, w)
                           for d in range(1, 32) for w in range(7))
        # Feb 29 counts as possible: leap years exist.
        self._possible = any(
            self._grid[(d - 1) * 7 + w]
            for m in self.months
            for d in range(1, _days_in_month(2000, m) + 1)
            for w in range(7))

    def _day_ok(self, day, wd):
        dom, dow = day in self.days, wd in self.weekdays
        if self._dom_star or self._dow_star:
            return dom and dow
        return dom or dow

    def __str__(self):
        return self._text

    def __repr__(self):
        return f"Cron({self._text!r})"

    def _key(self):
        return (self.minutes, self.hours, self.months, self._grid)

    def __eq__(self, other):
        return isinstance(other, Cron) and self._key() == other._key()

    def __hash__(self):
        return hash(self._key())

    # -- searching ---------------------------------------------------------

    def _hm_next(self, h, m):
        for hh in self.hours:
            if hh < h:
                continue
            i = bisect_left(self.minutes, m if hh == h else 0)
            if i < len(self.minutes):
                return hh, self.minutes[i]
        return None

    def _hm_prev(self, h, m):
        for hh in reversed(self.hours):
            if hh > h:
                continue
            i = bisect_right(self.minutes, m if hh == h else 59)
            if i:
                return hh, self.minutes[i - 1]
        return None

    def _day_matches(self, y, mo, d, wd0):
        return self._grid[(d - 1) * 7 + (wd0 + d - 1) % 7]

    def _first(self, t):
        """First fire >= t (minute-aligned), or None."""
        ymd = (t.year, t.month, t.day)
        for y in range(t.year, 10000):
            for mo in self.months:
                if (y, mo) < ymd[:2]:
                    continue
                wd0 = (date(y, mo, 1).weekday() + 1) % 7
                for d in range(1, _days_in_month(y, mo) + 1):
                    if (y, mo, d) < ymd or not self._day_matches(y, mo, d, wd0):
                        continue
                    if (y, mo, d) == ymd:
                        hm = self._hm_next(t.hour, t.minute)
                    else:
                        hm = (self.hours[0], self.minutes[0])
                    if hm:
                        return datetime(y, mo, d, *hm)
        return None

    def _last(self, t):
        """Last fire <= t (minute-aligned), or None."""
        ymd = (t.year, t.month, t.day)
        for y in range(t.year, 0, -1):
            for mo in reversed(self.months):
                if (y, mo) > ymd[:2]:
                    continue
                wd0 = (date(y, mo, 1).weekday() + 1) % 7
                for d in range(_days_in_month(y, mo), 0, -1):
                    if (y, mo, d) > ymd or not self._day_matches(y, mo, d, wd0):
                        continue
                    if (y, mo, d) == ymd:
                        hm = self._hm_prev(t.hour, t.minute)
                    else:
                        hm = (self.hours[-1], self.minutes[-1])
                    if hm:
                        return datetime(y, mo, d, *hm)
        return None


def _cron(expr):
    return expr if isinstance(expr, Cron) else Cron(expr)


def _floor(t):
    return t.replace(second=0, microsecond=0)


def next_fire(expr, after):
    """First fire time strictly later than `after`."""
    cron = _cron(expr)
    if not cron._possible:
        raise CronError("expression can never fire")
    try:
        result = cron._first(_floor(after) + _MINUTE)
    except OverflowError:
        result = None
    if result is None:
        raise CronError("next fire time is beyond the datetime range")
    return result


def prev_fire(expr, before):
    """Last fire time strictly earlier than `before`."""
    cron = _cron(expr)
    if not cron._possible:
        raise CronError("expression can never fire")
    try:
        result = cron._last(_floor(before - timedelta(microseconds=1)))
    except OverflowError:
        result = None
    if result is None:
        raise CronError("previous fire time is before the datetime range")
    return result


def fires_between(expr, start, end):
    """All fire times t with start <= t < end, ascending."""
    cron = _cron(expr)
    if end < start:
        raise ValueError("end must not be before start")
    out = []
    if not cron._possible:
        return out
    try:
        t = _floor(start)
        if t < start:
            t += _MINUTE
        while True:
            t = cron._first(t)
            if t is None or t >= end:
                break
            out.append(t)
            t += _MINUTE
    except OverflowError:
        pass
    return out
