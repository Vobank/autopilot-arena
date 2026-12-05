"""Fast forward/backward search over the calendar (no minute scanning)."""
from bisect import bisect_left, bisect_right
from datetime import date, datetime, timedelta

from ._cron import Cron
from ._errors import CronError

_MINUTE = timedelta(minutes=1)
_DIM = (0, 31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


def _dim(year, month):
    if month == 2 and year % 4 == 0 and (year % 100 or year % 400 == 0):
        return 29
    return _DIM[month]


def _weekday(year, month, day):
    """0-6, Sunday = 0."""
    return (date(year, month, day).weekday() + 1) % 7


def _as_cron(expr):
    return expr if isinstance(expr, Cron) else Cron(expr)


def _forward(cron, t):
    """First fire time >= t (minute-aligned)."""
    if not cron.can_fire:
        raise CronError(f"{cron} never fires")
    for year in range(t.year, 10000):
        for month in cron.months:
            if (year, month) < (t.year, t.month):
                continue
            for day in range(1, _dim(year, month) + 1):
                if (year, month, day) < (t.year, t.month, t.day):
                    continue
                if not cron.day_matches(day, _weekday(year, month, day)):
                    continue
                same = (year, month, day) == (t.year, t.month, t.day)
                hit = _time_ge(cron, *((t.hour, t.minute) if same else (0, 0)))
                if hit:
                    return datetime(year, month, day, *hit)
    raise CronError("no fire time before the end of the datetime range")


def _backward(cron, t):
    """Last fire time <= t (minute-aligned)."""
    if not cron.can_fire:
        raise CronError(f"{cron} never fires")
    for year in range(t.year, 0, -1):
        for month in reversed(cron.months):
            if (year, month) > (t.year, t.month):
                continue
            for day in range(_dim(year, month), 0, -1):
                if (year, month, day) > (t.year, t.month, t.day):
                    continue
                if not cron.day_matches(day, _weekday(year, month, day)):
                    continue
                same = (year, month, day) == (t.year, t.month, t.day)
                hit = _time_le(cron, *((t.hour, t.minute) if same else (23, 59)))
                if hit:
                    return datetime(year, month, day, *hit)
    raise CronError("no fire time before the start of the datetime range")


def _time_ge(cron, hour, minute):
    """Smallest scheduled (h, m) with (h, m) >= (hour, minute), or None."""
    i = bisect_left(cron.hours, hour)
    if i == len(cron.hours):
        return None
    if cron.hours[i] == hour:
        j = bisect_left(cron.minutes, minute)
        if j < len(cron.minutes):
            return hour, cron.minutes[j]
        i += 1
        if i == len(cron.hours):
            return None
    return cron.hours[i], cron.minutes[0]


def _time_le(cron, hour, minute):
    """Largest scheduled (h, m) with (h, m) <= (hour, minute), or None."""
    i = bisect_right(cron.hours, hour) - 1
    if i < 0:
        return None
    if cron.hours[i] == hour:
        j = bisect_right(cron.minutes, minute) - 1
        if j >= 0:
            return hour, cron.minutes[j]
        i -= 1
        if i < 0:
            return None
    return cron.hours[i], cron.minutes[-1]


def _floor(t):
    return t.replace(second=0, microsecond=0)


def next_fire(expr, after):
    """First fire time strictly later than `after`."""
    cron = _as_cron(expr)
    try:
        start = _floor(after) + _MINUTE
    except OverflowError:
        raise CronError("search leaves the datetime range") from None
    return _forward(cron, start)


def prev_fire(expr, before):
    """Last fire time strictly earlier than `before`."""
    cron = _as_cron(expr)
    t = _floor(before)
    try:
        if t == before:
            t -= _MINUTE
    except OverflowError:
        raise CronError("search leaves the datetime range") from None
    return _backward(cron, t)


def fires_between(expr, start, end):
    """All fire times t with start <= t < end, ascending."""
    cron = _as_cron(expr)
    if end < start:
        raise ValueError("end is before start")
    out = []
    try:
        t = _floor(start)
        if t < start:
            t += _MINUTE
        while t < end:
            t = _forward(cron, t)
            if t >= end:
                break
            out.append(t)
            t += _MINUTE
    except (CronError, OverflowError):
        pass
    return out
