"""Forward/backward search for fire times."""
from bisect import bisect_left, bisect_right
from calendar import monthrange
from datetime import date, datetime, timedelta

from .parser import Cron, CronError

_MINUTE = timedelta(minutes=1)
_HORIZON = 12  # years; the longest gap between fires is 8 (Feb 29 over 2100)
_RANGE_MSG = "expression never fires (or search left the datetime range)"


def _cron(expr):
    return expr if isinstance(expr, Cron) else Cron(expr)


def _floor(t):
    return t.replace(second=0, microsecond=0)


def _wd(y, m, d):
    return (date(y, m, d).weekday() + 1) % 7  # Sunday = 0


def _day_forward(c, d):
    """First matching date >= d."""
    for y in range(d.year, min(d.year + _HORIZON, 10000)):
        for m in c.months:
            if (y, m) < (d.year, d.month):
                continue
            first = d.day if (y, m) == (d.year, d.month) else 1
            for day in range(first, monthrange(y, m)[1] + 1):
                if c.day_matches(day, _wd(y, m, day)):
                    return date(y, m, day)
    raise CronError(_RANGE_MSG)


def _day_backward(c, d):
    """Last matching date <= d."""
    for y in range(d.year, max(d.year - _HORIZON, 0), -1):
        for m in reversed(c.months):
            if (y, m) > (d.year, d.month):
                continue
            last = monthrange(y, m)[1]
            if (y, m) == (d.year, d.month):
                last = d.day
            for day in range(last, 0, -1):
                if c.day_matches(day, _wd(y, m, day)):
                    return date(y, m, day)
    raise CronError(_RANGE_MSG)


def _next_inclusive(c, t):
    """First fire time >= t (t has whole minutes)."""
    while True:
        d = _day_forward(c, t.date())
        if d > t.date():
            t = datetime(d.year, d.month, d.day)
        i = bisect_left(c.hours, t.hour)
        if i < len(c.hours):
            if c.hours[i] == t.hour:
                j = bisect_left(c.minutes, t.minute)
                if j < len(c.minutes):
                    return t.replace(minute=c.minutes[j])
                i += 1
            if i < len(c.hours):
                return t.replace(hour=c.hours[i], minute=c.minutes[0])
        try:
            t = datetime(d.year, d.month, d.day) + timedelta(days=1)
        except OverflowError:
            raise CronError(_RANGE_MSG) from None


def _prev_inclusive(c, t):
    """Last fire time <= t (t has whole minutes)."""
    while True:
        d = _day_backward(c, t.date())
        if d < t.date():
            t = datetime(d.year, d.month, d.day, 23, 59)
        i = bisect_right(c.hours, t.hour) - 1
        if i >= 0:
            if c.hours[i] == t.hour:
                j = bisect_right(c.minutes, t.minute) - 1
                if j >= 0:
                    return t.replace(minute=c.minutes[j])
                i -= 1
            if i >= 0:
                return t.replace(hour=c.hours[i], minute=c.minutes[-1])
        try:
            t = datetime(d.year, d.month, d.day, 23, 59) - timedelta(days=1)
        except OverflowError:
            raise CronError(_RANGE_MSG) from None


def next_fire(expr, after):
    """First fire time strictly later than `after`."""
    c = _cron(expr)
    try:
        return _next_inclusive(c, _floor(after) + _MINUTE)
    except OverflowError:
        raise CronError(_RANGE_MSG) from None


def prev_fire(expr, before):
    """Last fire time strictly earlier than `before`."""
    c = _cron(expr)
    t = _floor(before)
    try:
        if t == before:
            t -= _MINUTE
        return _prev_inclusive(c, t)
    except OverflowError:
        raise CronError(_RANGE_MSG) from None


def fires_between(expr, start, end):
    """All fire times t with start <= t < end, ascending."""
    c = _cron(expr)
    if end < start:
        raise ValueError("end must not be before start")
    t = _floor(start)
    if t < start:
        t += _MINUTE
    result = []
    while t < end:
        try:
            f = _next_inclusive(c, t)
        except CronError:
            break
        if f >= end:
            break
        result.append(f)
        t = f + _MINUTE
    return result
