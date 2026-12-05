"""The Cron object and next/previous fire-time search."""
import calendar
from bisect import bisect_left, bisect_right
from datetime import date, datetime, timedelta

from .errors import CronError
from .parser import parse

_MINUTE = timedelta(minutes=1)


class Cron:
    def __init__(self, expr):
        self._text, sets, (self._dom_r, self._dow_r) = parse(expr)
        (self.minutes, self.hours, self.days,
         self.months, self.weekdays) = (tuple(sorted(s)) for s in sets)
        self._key = None

    def __str__(self):
        return self._text

    def __repr__(self):
        return f"Cron({self._text!r})"

    def day_matches(self, dom, weekday):
        """Classic cron rule; weekday is 0-6 with Sunday = 0."""
        dom_ok = dom in self.days
        dow_ok = weekday in self.weekdays
        if self._dom_r and self._dow_r:
            return dom_ok or dow_ok
        if self._dom_r:
            return dom_ok
        if self._dow_r:
            return dow_ok
        return True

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

    # -- search ---------------------------------------------------------

    def _month_days(self, year, month):
        """Sorted matching days of one month."""
        first = (date(year, month, 1).weekday() + 1) % 7  # Sunday = 0
        n = calendar.monthrange(year, month)[1]
        return [d for d in range(1, n + 1)
                if self.day_matches(d, (first + d - 1) % 7)]

    def _can_fire(self):
        """Whether some day exists in some year (Feb 29 counts)."""
        if self._dom_r and not self._dow_r:
            return any(d <= calendar.mdays[m] + (m == 2)
                       for m in self.months for d in self.days)
        return True

    def _time_next(self, h, m):
        hs, ms = self.hours, self.minutes
        i = bisect_left(hs, h)
        if i < len(hs) and hs[i] == h:
            j = bisect_left(ms, m)
            if j < len(ms):
                return h, ms[j]
            i += 1
        return (hs[i], ms[0]) if i < len(hs) else None

    def _time_prev(self, h, m):
        hs, ms = self.hours, self.minutes
        i = bisect_right(hs, h) - 1
        if i >= 0 and hs[i] == h:
            j = bisect_right(ms, m) - 1
            if j >= 0:
                return h, ms[j]
            i -= 1
        return (hs[i], ms[-1]) if i >= 0 else None

    def search_next(self, t):
        """First fire time >= t (t minute-aligned)."""
        if not self._can_fire():
            raise CronError(f"{self._text!r} can never fire")
        for year in range(t.year, 10000):
            for month in self.months:
                if (year, month) < (t.year, t.month):
                    continue
                for day in self._month_days(year, month):
                    if (year, month, day) < (t.year, t.month, t.day):
                        continue
                    if (year, month, day) == (t.year, t.month, t.day):
                        hm = self._time_next(t.hour, t.minute)
                    else:
                        hm = (self.hours[0], self.minutes[0])
                    if hm:
                        return datetime(year, month, day, *hm)
        raise CronError("no fire time before year 10000")

    def search_prev(self, t):
        """Last fire time <= t (t minute-aligned)."""
        if not self._can_fire():
            raise CronError(f"{self._text!r} can never fire")
        for year in range(t.year, 0, -1):
            for month in reversed(self.months):
                if (year, month) > (t.year, t.month):
                    continue
                for day in reversed(self._month_days(year, month)):
                    if (year, month, day) > (t.year, t.month, t.day):
                        continue
                    if (year, month, day) == (t.year, t.month, t.day):
                        hm = self._time_prev(t.hour, t.minute)
                    else:
                        hm = (self.hours[-1], self.minutes[-1])
                    if hm:
                        return datetime(year, month, day, *hm)
        raise CronError("no fire time after year 0")


def _cron(expr):
    return expr if isinstance(expr, Cron) else Cron(expr)


def _floor(dt):
    return dt.replace(second=0, microsecond=0)


def next_fire(expr, after):
    """First fire time strictly later than `after`."""
    cron = _cron(expr)
    try:
        t = _floor(after) + _MINUTE
    except OverflowError:
        raise CronError("search leaves the datetime range") from None
    return cron.search_next(t)


def prev_fire(expr, before):
    """Last fire time strictly earlier than `before`."""
    cron = _cron(expr)
    t = _floor(before)
    if t == before:
        try:
            t -= _MINUTE
        except OverflowError:
            raise CronError("search leaves the datetime range") from None
    return cron.search_prev(t)


def fires_between(expr, start, end):
    """All fire times t with start <= t < end, ascending."""
    cron = _cron(expr)
    if end < start:
        raise ValueError("end must not be before start")
    t = _floor(start)
    if t < start:
        try:
            t += _MINUTE
        except OverflowError:
            return []  # no minute-aligned time at or after start exists
    out = []
    while t < end:
        try:
            f = cron.search_next(t)
        except CronError:
            break
        if f >= end:
            break
        out.append(f)
        try:
            t = f + _MINUTE
        except OverflowError:
            break
    return out
