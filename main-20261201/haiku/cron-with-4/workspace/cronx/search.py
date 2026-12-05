"""Fire-time search: calendar-aware jumps instead of minute-by-minute scanning."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from datetime import datetime, timedelta
from functools import lru_cache

from .cron import Cron, CronError

__all__ = ["next_fire", "prev_fire", "fires_between"]

_ONE_MINUTE = timedelta(minutes=1)


@lru_cache(maxsize=256)
def _parse_cached(expr):
    return Cron(expr)


def _as_cron(expr):
    if isinstance(expr, Cron):
        return expr
    if isinstance(expr, str):
        return _parse_cached(expr)
    raise TypeError(f"expected a cron expression (str or Cron), not {type(expr).__name__}")


def _check_naive(value, name):
    if not isinstance(value, datetime):
        raise TypeError(f"{name} must be a datetime, not {type(value).__name__}")
    if value.tzinfo is not None:
        raise ValueError(f"{name} must be a naive datetime (no time zone)")


def _next_month_start(t):
    if t.month == 12:
        return datetime(t.year + 1, 1, 1)
    return datetime(t.year, t.month + 1, 1)


def _at_or_after(cron, t):
    """The first fire time >= t (t minute-aligned).

    Raises OverflowError or ValueError when the search leaves the datetime range.
    """
    hours, minutes = cron.hours, cron.minutes
    while True:
        if t.month not in cron.months:
            t = _next_month_start(t)
            continue
        if not cron.day_matches(t.day, (t.weekday() + 1) % 7):
            t = t.replace(hour=0, minute=0) + timedelta(days=1)
            continue
        i = bisect_left(hours, t.hour)
        if i == len(hours):
            t = t.replace(hour=0, minute=0) + timedelta(days=1)
            continue
        if hours[i] != t.hour:
            t = t.replace(hour=hours[i], minute=0)
        j = bisect_left(minutes, t.minute)
        if j == len(minutes):
            t = t.replace(minute=0) + timedelta(hours=1)
            continue
        return t.replace(minute=minutes[j])


def _at_or_before(cron, t):
    """The last fire time <= t (t minute-aligned).

    Raises OverflowError or ValueError when the search leaves the datetime range.
    """
    hours, minutes = cron.hours, cron.minutes
    while True:
        if t.month not in cron.months:
            t = datetime(t.year, t.month, 1) - _ONE_MINUTE
            continue
        if not cron.day_matches(t.day, (t.weekday() + 1) % 7):
            t = t.replace(hour=0, minute=0) - _ONE_MINUTE
            continue
        i = bisect_right(hours, t.hour) - 1
        if i < 0:
            t = t.replace(hour=0, minute=0) - _ONE_MINUTE
            continue
        if hours[i] != t.hour:
            t = t.replace(hour=hours[i], minute=59)
        j = bisect_right(minutes, t.minute) - 1
        if j < 0:
            t = t.replace(minute=0) - _ONE_MINUTE
            continue
        return t.replace(minute=minutes[j])


def next_fire(expr, after):
    """The first fire time strictly later than ``after``.

    ``expr`` is a cron expression string or a :class:`Cron`. Raises :class:`CronError` when the
    expression can never fire or no fire time exists within the datetime range.
    """
    cron = _as_cron(expr)
    _check_naive(after, "after")
    if not cron._satisfiable:
        raise CronError(f"{cron} can never fire")
    try:
        start = after.replace(second=0, microsecond=0) + _ONE_MINUTE
        return _at_or_after(cron, start)
    except (OverflowError, ValueError):
        raise CronError(f"no fire time of {cron} after {after} within the datetime range") from None


def prev_fire(expr, before):
    """The last fire time strictly earlier than ``before``.

    Raises :class:`CronError` when the expression can never fire or no fire time exists within
    the datetime range.
    """
    cron = _as_cron(expr)
    _check_naive(before, "before")
    if not cron._satisfiable:
        raise CronError(f"{cron} can never fire")
    try:
        # Latest minute-aligned time strictly before `before`. Never step past `before` (that
        # overflows at the end of the datetime range).
        start = before.replace(second=0, microsecond=0)
        if start == before:
            start -= _ONE_MINUTE
        return _at_or_before(cron, start)
    except (OverflowError, ValueError):
        raise CronError(f"no fire time of {cron} before {before} within the datetime range") from None


def fires_between(expr, start, end):
    """Every fire time ``t`` with ``start <= t < end``, ascending."""
    cron = _as_cron(expr)
    _check_naive(start, "start")
    _check_naive(end, "end")
    if end < start:
        raise ValueError("end must not be earlier than start")
    if end == start or not cron._satisfiable:
        return []
    result = []
    try:
        t = start.replace(second=0, microsecond=0)
        if t != start:
            t += _ONE_MINUTE
        while True:
            t = _at_or_after(cron, t)
            if t >= end:
                break
            result.append(t)
            t += _ONE_MINUTE
    except (OverflowError, ValueError):
        # Ran off the end of the datetime range: no later fire times exist.
        pass
    return result
