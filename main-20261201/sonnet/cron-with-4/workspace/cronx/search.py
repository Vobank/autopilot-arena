"""Forward/backward search for fire times without scanning minute by minute."""

import calendar
from bisect import bisect_left, bisect_right
from datetime import date, datetime, timedelta

from .cron import Cron, CronError

_MINUTE = timedelta(minutes=1)
_MICRO = timedelta(microseconds=1)


def _coerce(c):
    return c if isinstance(c, Cron) else Cron(c)


def _check(c):
    if not c.can_fire():
        raise CronError(f"expression {c} can never fire")


def _next_date(c, d):
    """First matching date >= d."""
    y, m, start = d.year, d.month, d.day
    while y <= 9999:
        if m in c.months:
            for day in range(start, calendar.monthrange(y, m)[1] + 1):
                if c.date_matches(y, m, day):
                    return date(y, m, day)
        m, start = m + 1, 1
        if m == 13:
            y, m = y + 1, 1
    raise CronError("no fire time up to year 9999")


def _prev_date(c, d):
    """Last matching date <= d."""
    y, m, end = d.year, d.month, d.day
    while y >= 1:
        if m in c.months:
            for day in range(min(end, calendar.monthrange(y, m)[1]), 0, -1):
                if c.date_matches(y, m, day):
                    return date(y, m, day)
        m, end = m - 1, 31
        if m == 0:
            y, m = y - 1, 12
    raise CronError("no fire time down to year 1")


def _first_ge(c, t):
    """First fire time >= t (t minute-aligned)."""
    _check(c)
    while True:
        d = _next_date(c, t.date())
        if d > t.date():
            return datetime(d.year, d.month, d.day, c.hours[0], c.minutes[0])
        i = bisect_left(c.hours, t.hour)
        if i < len(c.hours):
            if c.hours[i] == t.hour:
                j = bisect_left(c.minutes, t.minute)
                if j < len(c.minutes):
                    return datetime(d.year, d.month, d.day, t.hour, c.minutes[j])
                i += 1
            if i < len(c.hours):
                return datetime(d.year, d.month, d.day, c.hours[i], c.minutes[0])
        try:
            t = datetime(d.year, d.month, d.day) + timedelta(days=1)
        except OverflowError:
            raise CronError("search left the datetime range") from None


def _last_le(c, t):
    """Last fire time <= t (t minute-aligned)."""
    _check(c)
    while True:
        d = _prev_date(c, t.date())
        if d < t.date():
            return datetime(d.year, d.month, d.day, c.hours[-1], c.minutes[-1])
        i = bisect_right(c.hours, t.hour) - 1
        if i >= 0:
            if c.hours[i] == t.hour:
                j = bisect_right(c.minutes, t.minute) - 1
                if j >= 0:
                    return datetime(d.year, d.month, d.day, t.hour, c.minutes[j])
                i -= 1
            if i >= 0:
                return datetime(d.year, d.month, d.day, c.hours[i], c.minutes[-1])
        try:
            t = datetime(d.year, d.month, d.day, 23, 59) - timedelta(days=1)
        except OverflowError:
            raise CronError("search left the datetime range") from None


def next_fire(expr, after):
    """First fire time strictly later than `after`."""
    c = _coerce(expr)
    try:
        t = after.replace(second=0, microsecond=0) + _MINUTE
    except OverflowError:
        raise CronError("search left the datetime range") from None
    return _first_ge(c, t)


def prev_fire(expr, before):
    """Last fire time strictly earlier than `before`."""
    c = _coerce(expr)
    try:
        t = (before - _MICRO).replace(second=0, microsecond=0)
    except OverflowError:
        raise CronError("search left the datetime range") from None
    return _last_le(c, t)


def fires_between(expr, start, end):
    """All fire times t with start <= t < end, ascending."""
    c = _coerce(expr)
    if end < start:
        raise ValueError("end must not be before start")
    if not c.can_fire():
        return []
    t = start.replace(second=0, microsecond=0)
    out = []
    try:
        if t < start:
            t += _MINUTE
        while t < end:
            t = _first_ge(c, t)
            if t >= end:
                break
            out.append(t)
            t += _MINUTE
    except (CronError, OverflowError):
        pass  # ran off the end of the datetime range
    return out
