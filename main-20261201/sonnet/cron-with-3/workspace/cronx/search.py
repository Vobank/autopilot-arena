"""Finding fire times without scanning minute by minute."""

import calendar
from bisect import bisect_left, bisect_right
from datetime import date, datetime, timedelta

from .errors import CronError
from .expr import Cron

_MINUTE = timedelta(minutes=1)


def _coerce(expr):
    return expr if isinstance(expr, Cron) else Cron(expr)


def _matching_days(cron, year, month):
    """Ascending days of the month that match the day rule."""
    first = (date(year, month, 1).weekday() + 1) % 7  # Sunday = 0
    table = cron._day_table
    return [d for d in range(1, calendar.monthrange(year, month)[1] + 1)
            if table[d][(first + d - 1) % 7]]


def _find_next(cron, t):
    """First fire time >= t (t minute-aligned)."""
    if not cron.can_fire():
        raise CronError(f"{cron} never fires")
    return _scan_next(cron, t)


def _scan_next(cron, t):
    """Like _find_next, for an expression already known to be able to fire."""
    times = cron._times
    for year in range(t.year, 10000):
        for month in cron.months:
            if (year, month) < (t.year, t.month):
                continue
            for day in _matching_days(cron, year, month):
                if (year, month, day) < (t.year, t.month, t.day):
                    continue
                if (year, month, day) == (t.year, t.month, t.day):
                    i = bisect_left(times, (t.hour, t.minute))
                else:
                    i = 0
                if i < len(times):
                    h, m = times[i]
                    return datetime(year, month, day, h, m)
    raise CronError("no fire time before the end of year 9999")


def _find_prev(cron, t):
    """Last fire time <= t (t minute-aligned)."""
    if not cron.can_fire():
        raise CronError(f"{cron} never fires")
    times = cron._times
    for year in range(t.year, 0, -1):
        for month in reversed(cron.months):
            if (year, month) > (t.year, t.month):
                continue
            for day in reversed(_matching_days(cron, year, month)):
                if (year, month, day) > (t.year, t.month, t.day):
                    continue
                if (year, month, day) == (t.year, t.month, t.day):
                    i = bisect_right(times, (t.hour, t.minute))
                else:
                    i = len(times)
                if i > 0:
                    h, m = times[i - 1]
                    return datetime(year, month, day, h, m)
    raise CronError("no fire time after the start of year 1")


def _floor(dt):
    return dt.replace(second=0, microsecond=0)


def next_fire(expr, after):
    """First fire time strictly later than ``after``."""
    cron = _coerce(expr)
    try:
        return _find_next(cron, _floor(after) + _MINUTE)
    except OverflowError:
        raise CronError("search leaves the datetime range") from None


def prev_fire(expr, before):
    """Last fire time strictly earlier than ``before``."""
    cron = _coerce(expr)
    floor = _floor(before)
    try:
        limit = floor if floor != before else floor - _MINUTE
    except OverflowError:
        raise CronError("search leaves the datetime range") from None
    return _find_prev(cron, limit)


def fires_between(expr, start, end):
    """All fire times t with ``start <= t < end``, ascending."""
    cron = _coerce(expr)
    if end < start:
        raise ValueError("end must not be before start")
    if end == start or not cron.can_fire():
        return []
    first = _floor(start)
    if first < start:
        first += _MINUTE
    result = []
    try:
        while True:
            t = _scan_next(cron, first)
            if t >= end:
                return result
            result.append(t)
            first = t + _MINUTE
    except (CronError, OverflowError):
        return result  # ran off the end of the datetime range
