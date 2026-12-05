"""Searching fire times of a cron expression over naive datetimes."""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from calendar import monthrange
from datetime import date, datetime, timedelta

from .expression import Cron, CronError

__all__ = ["next_fire", "prev_fire", "fires_between"]

_MINUTE = timedelta(minutes=1)
_MINUTES_PER_DAY = 24 * 60

# Every valid expression fires again within 8 years (the longest gap between leap years is
# 2096-2104). A search that runs this many months past its start without a fire can never fire.
_MAX_MONTHS_SCANNED = 12 * 9 + 12


class _NoFire(CronError):
    """No fire time exists in the direction searched (never fires, or the datetime range ends)."""


def _coerce(expr):
    return expr if isinstance(expr, Cron) else Cron(expr)


def _check_naive(value):
    if not isinstance(value, datetime):
        raise TypeError(f"expected datetime, got {type(value).__name__}")
    if value.tzinfo is not None:
        raise ValueError("naive datetime required (no time zones)")


def _floor(value):
    return value.replace(second=0, microsecond=0)


def _plus_minutes(value, minutes):
    try:
        return value + minutes * _MINUTE
    except OverflowError:
        raise _NoFire("search leaves the datetime range") from None


def _out_of_range():
    return _NoFire("no fire time within the datetime range (years 1-9999)")


def _next_day(year, month, day):
    if day < monthrange(year, month)[1]:
        return year, month, day + 1
    if month < 12:
        return year, month + 1, 1
    return year + 1, 1, 1


def _prev_day(year, month, day):
    if day > 1:
        return year, month, day - 1
    if month > 1:
        return year, month - 1, monthrange(year, month - 1)[1]
    return year - 1, 12, 31


def _first_at_or_after(cron, when):
    """The first fire time at or after ``when`` (a minute-aligned naive datetime)."""
    year, month, day = when.year, when.month, when.day
    minute_of_day = when.hour * 60 + when.minute
    start_index = year * 12 + month
    times = cron._daytimes
    while True:
        if not 1 <= year <= 9999:
            raise _out_of_range()
        if year * 12 + month - start_index > _MAX_MONTHS_SCANNED:
            raise _NoFire(f"cron expression {str(cron)!r} never fires")
        if month not in cron._months:
            year, month, day, minute_of_day = year + (month == 12), month % 12 + 1, 1, 0
            continue
        if cron._matches_day(day, (date(year, month, day).weekday() + 1) % 7):
            index = bisect_left(times, minute_of_day)
            if index < len(times):
                value = times[index]
                return datetime(year, month, day, value // 60, value % 60)
        year, month, day = _next_day(year, month, day)
        minute_of_day = 0


def _last_at_or_before(cron, when):
    """The last fire time at or before ``when`` (a minute-aligned naive datetime)."""
    year, month, day = when.year, when.month, when.day
    minute_of_day = when.hour * 60 + when.minute
    start_index = year * 12 + month
    times = cron._daytimes
    while True:
        if not 1 <= year <= 9999:
            raise _out_of_range()
        if start_index - (year * 12 + month) > _MAX_MONTHS_SCANNED:
            raise _NoFire(f"cron expression {str(cron)!r} never fires")
        if month not in cron._months:
            if month == 1:
                year, month, day = year - 1, 12, 31
            else:
                month -= 1
                day = monthrange(year, month)[1]
            minute_of_day = _MINUTES_PER_DAY - 1
            continue
        if cron._matches_day(day, (date(year, month, day).weekday() + 1) % 7):
            index = bisect_right(times, minute_of_day) - 1
            if index >= 0:
                value = times[index]
                return datetime(year, month, day, value // 60, value % 60)
        year, month, day = _prev_day(year, month, day)
        minute_of_day = _MINUTES_PER_DAY - 1


def next_fire(expr_or_cron, after):
    """The first fire time strictly later than ``after``."""
    cron = _coerce(expr_or_cron)
    _check_naive(after)
    return _first_at_or_after(cron, _plus_minutes(_floor(after), 1))


def prev_fire(expr_or_cron, before):
    """The last fire time strictly earlier than ``before``."""
    cron = _coerce(expr_or_cron)
    _check_naive(before)
    floor = _floor(before)
    target = floor if floor < before else _plus_minutes(floor, -1)
    return _last_at_or_before(cron, target)


def fires_between(expr_or_cron, start, end):
    """Every fire time ``t`` with ``start <= t < end``, ascending."""
    cron = _coerce(expr_or_cron)
    _check_naive(start)
    _check_naive(end)
    if end < start:
        raise ValueError("end is before start")
    fires = []
    if end == start:
        return fires
    floor = _floor(start)
    try:
        current = _first_at_or_after(cron, floor if floor == start else _plus_minutes(floor, 1))
        while current < end:
            fires.append(current)
            current = _first_at_or_after(cron, _plus_minutes(current, 1))
    except _NoFire:
        # No fire time exists beyond this point (or the datetime range ends): the list is complete.
        pass
    return fires
