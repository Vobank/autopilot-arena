"""Searching for fire times.

The searches step through the calendar one unit at a time (month, day, hour,
minute), skipping whole units that cannot match. Each step only moves forward or
backward, so the cost depends on how far apart fire times are, not on the length
of the search range.
"""

from datetime import datetime, timedelta

from .cron import Cron, CronError

__all__ = ["fires_between", "next_fire", "prev_fire"]

_MINUTE = timedelta(minutes=1)
_HOUR = timedelta(hours=1)
_DAY = timedelta(days=1)


def _as_cron(expr_or_cron):
    return expr_or_cron if isinstance(expr_or_cron, Cron) else Cron(expr_or_cron)


def _forward(cron, moment, strict):
    """Earliest fire time >= ``moment`` (> when ``strict``), or None if there is none."""
    if not cron._satisfiable:
        return None
    try:
        floor = moment.replace(second=0, microsecond=0)
        t = floor + _MINUTE if strict or floor != moment else floor
        while True:
            if t.month not in cron._month_set:
                year, month = (t.year + 1, 1) if t.month == 12 else (t.year, t.month + 1)
                t = datetime(year, month, 1)
            elif not cron._day_matches(t.day, t.isoweekday() % 7):
                t = t.replace(hour=0, minute=0) + _DAY
            elif t.hour not in cron._hour_set:
                t = t.replace(minute=0) + _HOUR
            elif t.minute not in cron._minute_set:
                t += _MINUTE
            else:
                return t
    except (OverflowError, ValueError):
        # Stepping past datetime.max (year 9999) ends the search.
        return None


def _backward(cron, moment, strict):
    """Latest fire time <= ``moment`` (< when ``strict``), or None if there is none."""
    if not cron._satisfiable:
        return None
    try:
        floor = moment.replace(second=0, microsecond=0)
        t = floor - _MINUTE if strict and floor == moment else floor
        while True:
            if t.month not in cron._month_set:
                t = t.replace(day=1, hour=0, minute=0) - _MINUTE
            elif not cron._day_matches(t.day, t.isoweekday() % 7):
                t = t.replace(hour=0, minute=0) - _MINUTE
            elif t.hour not in cron._hour_set:
                t = t.replace(minute=0) - _MINUTE
            elif t.minute not in cron._minute_set:
                t -= _MINUTE
            else:
                return t
    except (OverflowError, ValueError):
        # Stepping before datetime.min (year 1) ends the search.
        return None


def next_fire(expr_or_cron, after):
    """Return the first fire time strictly later than ``after``."""
    cron = _as_cron(expr_or_cron)
    found = _forward(cron, after, strict=True)
    if found is None:
        raise CronError(f"{cron} has no fire time after {after} within the datetime range")
    return found


def prev_fire(expr_or_cron, before):
    """Return the last fire time strictly earlier than ``before``."""
    cron = _as_cron(expr_or_cron)
    found = _backward(cron, before, strict=True)
    if found is None:
        raise CronError(f"{cron} has no fire time before {before} within the datetime range")
    return found


def fires_between(expr_or_cron, start, end):
    """Return every fire time ``t`` with ``start <= t < end``, in ascending order."""
    if end < start:
        raise ValueError(f"end {end} is before start {start}")
    cron = _as_cron(expr_or_cron)
    fires = []
    if end == start:
        return fires
    current = _forward(cron, start, strict=False)
    while current is not None and current < end:
        fires.append(current)
        current = _forward(cron, current, strict=True)
    return fires
