"""Forward and backward search for fire times."""

from calendar import monthrange
from datetime import date, datetime, timedelta

from .parser import Cron, CronError

_MINUTE = timedelta(minutes=1)


def _as_cron(expr):
    return expr if isinstance(expr, Cron) else Cron(expr)


def _floor(t):
    return t.replace(second=0, microsecond=0)


def _can_fire(cron):
    """True if some month/day combination of the expression exists."""
    for month in cron.months:
        # February counts 29 days: leap years exist.
        for day in range(1, monthrange(2000, month)[1] + 1):
            if any(cron.day_matches(day, w) for w in range(7)):
                return True
    return False


def _day_ok(cron, y, m, d):
    return cron.day_matches(d, (date(y, m, d).weekday() + 1) % 7)


def _first_at_or_after(cron, t):
    """Earliest fire >= t (t minute-aligned), or None past year 9999."""
    for y in range(t.year, 10000):
        for m in cron.months:
            if (y, m) < (t.year, t.month):
                continue
            for d in range(1, monthrange(y, m)[1] + 1):
                if (y, m, d) < (t.year, t.month, t.day) or not _day_ok(cron, y, m, d):
                    continue
                same = (y, m, d) == (t.year, t.month, t.day)
                for h in cron.hours:
                    if same and h < t.hour:
                        continue
                    for mi in cron.minutes:
                        if same and (h, mi) < (t.hour, t.minute):
                            continue
                        return datetime(y, m, d, h, mi)
    return None


def _last_at_or_before(cron, t):
    """Latest fire <= t (t minute-aligned), or None before year 1."""
    for y in range(t.year, 0, -1):
        for m in reversed(cron.months):
            if (y, m) > (t.year, t.month):
                continue
            for d in range(monthrange(y, m)[1], 0, -1):
                if (y, m, d) > (t.year, t.month, t.day) or not _day_ok(cron, y, m, d):
                    continue
                same = (y, m, d) == (t.year, t.month, t.day)
                for h in reversed(cron.hours):
                    if same and h > t.hour:
                        continue
                    for mi in reversed(cron.minutes):
                        if same and (h, mi) > (t.hour, t.minute):
                            continue
                        return datetime(y, m, d, h, mi)
    return None


def next_fire(expr, after):
    """First fire time strictly later than `after`."""
    cron = _as_cron(expr)
    if not _can_fire(cron):
        raise CronError(f"{cron} never fires")
    try:
        result = _first_at_or_after(cron, _floor(after) + _MINUTE)
    except OverflowError:
        result = None
    if result is None:
        raise CronError("next fire time is beyond the datetime range")
    return result


def prev_fire(expr, before):
    """Last fire time strictly earlier than `before`."""
    cron = _as_cron(expr)
    if not _can_fire(cron):
        raise CronError(f"{cron} never fires")
    floor = _floor(before)
    try:
        start = floor if floor < before else floor - _MINUTE
        result = _last_at_or_before(cron, start)
    except OverflowError:
        result = None
    if result is None:
        raise CronError("previous fire time is before the datetime range")
    return result


def fires_between(expr, start, end):
    """All fire times t with start <= t < end, ascending."""
    if end < start:
        raise ValueError("end must not be before start")
    cron = _as_cron(expr)
    if end == start or not _can_fire(cron):
        return []
    floor = _floor(start)
    t = floor if floor == start else floor + _MINUTE
    result = []
    while True:
        t = _first_at_or_after(cron, t)
        if t is None or t >= end:
            return result
        result.append(t)
        try:
            t += _MINUTE
        except OverflowError:
            return result
