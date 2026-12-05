"""Next/previous fire-time search, skipping field by field."""
from bisect import bisect_left, bisect_right
from datetime import datetime, timedelta

from .parser import Cron, CronError

_MINUTE = timedelta(minutes=1)


def _coerce(c):
    return c if isinstance(c, Cron) else Cron(c)


def _floor(dt):
    return dt.replace(second=0, microsecond=0)


def _time_at_or_after(cron, h, m):
    """Smallest allowed (hour, minute) >= (h, m), or None."""
    hours, minutes = cron.hours, cron.minutes
    i = bisect_left(hours, h)
    if i == len(hours):
        return None
    if hours[i] == h:
        j = bisect_left(minutes, m)
        if j < len(minutes):
            return h, minutes[j]
        i += 1
        if i == len(hours):
            return None
    return hours[i], minutes[0]


def _time_at_or_before(cron, h, m):
    """Largest allowed (hour, minute) <= (h, m), or None."""
    hours, minutes = cron.hours, cron.minutes
    i = bisect_right(hours, h) - 1
    if i < 0:
        return None
    if hours[i] == h:
        j = bisect_right(minutes, m) - 1
        if j >= 0:
            return h, minutes[j]
        i -= 1
        if i < 0:
            return None
    return hours[i], minutes[-1]


def next_fire(expr, after):
    """First fire time strictly after `after`."""
    cron = _coerce(expr)
    if not cron.can_fire():
        raise CronError(f"{cron} never fires")
    try:
        t = _floor(after) + _MINUTE
    except OverflowError:
        raise CronError("search leaves the datetime range") from None
    for year in range(t.year, 10000):
        for month in cron.months:
            if (year, month) < (t.year, t.month):
                continue
            for day in cron.month_days(year, month):
                if (year, month, day) < (t.year, t.month, t.day):
                    continue
                if (year, month, day) == (t.year, t.month, t.day):
                    hm = _time_at_or_after(cron, t.hour, t.minute)
                else:
                    hm = cron.hours[0], cron.minutes[0]
                if hm:
                    return datetime(year, month, day, *hm)
    raise CronError("search leaves the datetime range")


def prev_fire(expr, before):
    """Last fire time strictly before `before`."""
    cron = _coerce(expr)
    if not cron.can_fire():
        raise CronError(f"{cron} never fires")
    t = _floor(before)
    if t == before:
        if t == datetime.min:
            raise CronError("search leaves the datetime range")
        t -= _MINUTE
    for year in range(t.year, 0, -1):
        for month in reversed(cron.months):
            if (year, month) > (t.year, t.month):
                continue
            for day in reversed(cron.month_days(year, month)):
                if (year, month, day) > (t.year, t.month, t.day):
                    continue
                if (year, month, day) == (t.year, t.month, t.day):
                    hm = _time_at_or_before(cron, t.hour, t.minute)
                else:
                    hm = cron.hours[-1], cron.minutes[-1]
                if hm:
                    return datetime(year, month, day, *hm)
    raise CronError("search leaves the datetime range")


def fires_between(expr, start, end):
    """All fire times t with start <= t < end, ascending."""
    cron = _coerce(expr)
    if end < start:
        raise ValueError("end is before start")
    out = []
    if end == start or not cron.can_fire():
        return out
    h, m = start.hour, start.minute
    if (start == _floor(start)
            and _time_at_or_after(cron, h, m) == (h, m)
            and cron.day_matches(start.year, start.month, start.day)):
        out.append(start)
    cur = start
    while True:
        try:
            cur = next_fire(cron, cur)
        except CronError:
            break
        if cur >= end:
            break
        out.append(cur)
    return out
