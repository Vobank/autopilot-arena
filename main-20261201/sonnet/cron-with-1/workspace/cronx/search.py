"""Fire-time search: jumps field by field instead of scanning minutes."""

from bisect import bisect_left, bisect_right
from calendar import monthrange
from datetime import date, datetime, timedelta

from ._errors import CronError
from .cron import Cron

_MINUTE = timedelta(minutes=1)
_NEVER = "expression can never fire"
_RANGE = "search leaves the datetime range"


def _cron(expr):
    return expr if isinstance(expr, Cron) else Cron(expr)


def _weekday(y, m, d):
    return (date(y, m, d).weekday() + 1) % 7  # Sunday = 0


def _first_ge(values, x):
    i = bisect_left(values, x)
    return values[i] if i < len(values) else None


def _last_le(values, x):
    i = bisect_right(values, x)
    return values[i - 1] if i else None


def _forward(c, t):
    """Smallest fire time >= t (t is minute-aligned), or None past year 9999."""
    y, mo, d, h, mi = t.year, t.month, t.day, t.hour, t.minute
    while y <= 9999:
        m = _first_ge(c.months, mo)
        if m is None:
            y, mo, d, h, mi = y + 1, 1, 1, 0, 0
            continue
        if m > mo:
            mo, d, h, mi = m, 1, 0, 0
        dim = monthrange(y, mo)[1]
        day = next((x for x in range(d, dim + 1)
                    if c.day_matches(x, _weekday(y, mo, x))), None)
        if day is None:
            y, mo = (y + 1, 1) if mo == 12 else (y, mo + 1)
            d, h, mi = 1, 0, 0
            continue
        if day > d:
            d, h, mi = day, 0, 0
        hh = _first_ge(c.hours, h)
        if hh is None:
            d, h, mi = d + 1, 0, 0
            continue
        if hh > h:
            h, mi = hh, 0
        mm = _first_ge(c.minutes, mi)
        if mm is None:
            h, mi = h + 1, 0
            continue
        return datetime(y, mo, d, h, mm)
    return None


def _backward(c, t):
    """Largest fire time <= t (t is minute-aligned), or None before year 1."""
    y, mo, d, h, mi = t.year, t.month, t.day, t.hour, t.minute
    while y >= 1:
        m = _last_le(c.months, mo)
        if m is None:
            y, mo, d, h, mi = y - 1, 12, 31, 23, 59
            continue
        if m < mo:
            mo, d, h, mi = m, 31, 23, 59
        dim = monthrange(y, mo)[1]
        if d > dim:
            d, h, mi = dim, 23, 59
        day = next((x for x in range(d, 0, -1)
                    if c.day_matches(x, _weekday(y, mo, x))), None)
        if day is None:
            y, mo = (y - 1, 12) if mo == 1 else (y, mo - 1)
            d, h, mi = 31, 23, 59
            continue
        if day < d:
            d, h, mi = day, 23, 59
        hh = _last_le(c.hours, h)
        if hh is None:
            d, h, mi = d - 1, 23, 59
            continue
        if hh < h:
            h, mi = hh, 59
        mm = _last_le(c.minutes, mi)
        if mm is None:
            h, mi = h - 1, 59
            continue
        return datetime(y, mo, d, h, mm)
    return None


def _floor(t):
    return t.replace(second=0, microsecond=0)


def _ceil(t):
    f = _floor(t)
    return f if f == t else f + _MINUTE


def next_fire(expr, after):
    """First fire time strictly later than `after`."""
    c = _cron(expr)
    if c.never_fires():
        raise CronError(_NEVER)
    try:
        start = _floor(after) + _MINUTE
    except OverflowError:
        raise CronError(_RANGE) from None
    result = _forward(c, start)
    if result is None:
        raise CronError(_RANGE)
    return result


def prev_fire(expr, before):
    """Last fire time strictly earlier than `before`."""
    c = _cron(expr)
    if c.never_fires():
        raise CronError(_NEVER)
    try:
        start = _ceil(before) - _MINUTE
    except OverflowError:
        raise CronError(_RANGE) from None
    result = _backward(c, start)
    if result is None:
        raise CronError(_RANGE)
    return result


def fires_between(expr, start, end):
    """Every fire time t with start <= t < end, ascending."""
    c = _cron(expr)
    if end < start:
        raise ValueError("end must not be earlier than start")
    if c.never_fires():
        return []
    try:
        t = _ceil(start)
    except OverflowError:
        return []
    out = []
    while True:
        t = _forward(c, t)
        if t is None or t >= end:
            return out
        out.append(t)
        try:
            t += _MINUTE
        except OverflowError:
            return out
