"""Finding fire times of cron expressions.

Searches move field by field (month, day, hour, minute) rather than minute by minute,
so each step either accepts a field or jumps past the part of the calendar that cannot
match. Times are naive datetimes at minute resolution.
"""

from bisect import bisect_left, bisect_right
from datetime import datetime, timedelta

from .expression import Cron, CronError

__all__ = ["next_fire", "prev_fire", "fires_between"]

_ONE_MINUTE = timedelta(minutes=1)
_ONE_HOUR = timedelta(hours=1)
_ONE_DAY = timedelta(days=1)


def _coerce(expr):
    return expr if isinstance(expr, Cron) else Cron(expr)


def _check_time(value, label):
    if not isinstance(value, datetime):
        raise TypeError(f"{label} must be a datetime.datetime, not {type(value).__name__}")
    if value.tzinfo is not None:
        raise ValueError(f"{label} must be a naive datetime (no tzinfo)")


def _shift(moment, delta):
    """Add delta, or return None when the result would leave the datetime range."""
    try:
        return moment + delta
    except OverflowError:
        return None


def _floor_minute(moment):
    return moment.replace(second=0, microsecond=0)


def _ceil_minute(moment):
    floor = _floor_minute(moment)
    return moment if floor == moment else _shift(floor, _ONE_MINUTE)


def _first_at_least(values, value):
    index = bisect_left(values, value)
    return values[index] if index < len(values) else None


def _last_at_most(values, value):
    index = bisect_right(values, value)
    return values[index - 1] if index > 0 else None


def _weekday(moment):
    """Cron weekday: Sunday = 0 ... Saturday = 6."""
    return moment.isoweekday() % 7


def _next_at_or_after(cron, moment):
    """Earliest fire time >= moment (minute-aligned), or None if the range is exhausted."""
    try:
        while True:
            if moment.month not in cron._months:
                if moment.month == 12:
                    moment = datetime(moment.year + 1, 1, 1)
                else:
                    moment = datetime(moment.year, moment.month + 1, 1)
                continue
            if (moment.day, _weekday(moment)) not in cron._matching_days:
                moment = moment.replace(hour=0, minute=0) + _ONE_DAY
                continue
            if moment.hour not in cron._hours:
                hour = _first_at_least(cron._hours, moment.hour)
                if hour is None:
                    moment = moment.replace(hour=0, minute=0) + _ONE_DAY
                else:
                    moment = moment.replace(hour=hour, minute=0)
                continue
            if moment.minute not in cron._minutes:
                minute = _first_at_least(cron._minutes, moment.minute)
                if minute is None:
                    moment = moment.replace(minute=0) + _ONE_HOUR
                else:
                    moment = moment.replace(minute=minute)
                continue
            return moment
    except (OverflowError, ValueError):
        return None


def _prev_at_or_before(cron, moment):
    """Latest fire time <= moment (minute-aligned), or None if the range is exhausted."""
    try:
        while True:
            if moment.month not in cron._months:
                moment = moment.replace(day=1, hour=0, minute=0) - _ONE_MINUTE
                continue
            if (moment.day, _weekday(moment)) not in cron._matching_days:
                moment = moment.replace(hour=0, minute=0) - _ONE_MINUTE
                continue
            if moment.hour not in cron._hours:
                hour = _last_at_most(cron._hours, moment.hour)
                if hour is None:
                    moment = moment.replace(hour=0, minute=0) - _ONE_MINUTE
                else:
                    moment = moment.replace(hour=hour, minute=59)
                continue
            if moment.minute not in cron._minutes:
                minute = _last_at_most(cron._minutes, moment.minute)
                if minute is None:
                    moment = moment.replace(minute=0) - _ONE_MINUTE
                else:
                    moment = moment.replace(minute=minute)
                continue
            return moment
    except (OverflowError, ValueError):
        return None


def _require_firing(cron, expr):
    if not cron._can_fire:
        raise CronError(f"cron expression {str(cron)!r} can never fire")


def next_fire(expr, after):
    """Return the first fire time strictly later than ``after``."""
    cron = _coerce(expr)
    _check_time(after, "after")
    _require_firing(cron, expr)
    start = _shift(_floor_minute(after), _ONE_MINUTE)
    result = None if start is None else _next_at_or_after(cron, start)
    if result is None:
        raise CronError(f"no fire time after {after!r} within the datetime range")
    return result


def prev_fire(expr, before):
    """Return the last fire time strictly earlier than ``before``."""
    cron = _coerce(expr)
    _check_time(before, "before")
    _require_firing(cron, expr)
    floor = _floor_minute(before)
    latest = floor if floor < before else _shift(floor, -_ONE_MINUTE)
    result = None if latest is None else _prev_at_or_before(cron, latest)
    if result is None:
        raise CronError(f"no fire time before {before!r} within the datetime range")
    return result


def fires_between(expr, start, end):
    """Return every fire time t with start <= t < end, in ascending order."""
    cron = _coerce(expr)
    _check_time(start, "start")
    _check_time(end, "end")
    if end < start:
        raise ValueError("end must not be earlier than start")
    if end == start or not cron._can_fire:
        return []

    fires = []
    cursor = _ceil_minute(start)
    while cursor is not None:
        fire = _next_at_or_after(cron, cursor)
        if fire is None or fire >= end:
            break
        fires.append(fire)
        cursor = _shift(fire, _ONE_MINUTE)
    return fires
