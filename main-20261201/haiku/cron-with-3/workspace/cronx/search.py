"""Searching fire times of cron expressions in naive ``datetime`` values."""

from bisect import bisect_left, bisect_right
from datetime import datetime, timedelta

from .expression import Cron, CronError

__all__ = ["next_fire", "prev_fire", "fires_between"]

_MINUTE = timedelta(minutes=1)
_DAY = timedelta(days=1)
_HOUR = timedelta(hours=1)
# The Gregorian calendar repeats every 400 years (a whole number of weeks), so an
# expression that has no fire time in that span never has one.
_CYCLE_YEARS = 401
_OUT_OF_RANGE = "no fire time within the datetime range"
_NEVER = "expression never fires"


def _as_cron(expr_or_cron):
    return expr_or_cron if isinstance(expr_or_cron, Cron) else Cron(expr_or_cron)


def _check_naive(value, name):
    if not isinstance(value, datetime):
        raise TypeError(f"{name} must be a datetime.datetime, not {type(value).__name__}")
    if value.tzinfo is not None:
        raise ValueError(f"{name} must be a naive datetime (no time zone)")


def _next_at_or_after(cron, moment, limit_year):
    """The first fire time at or after ``moment`` (a whole minute)."""
    minutes, hours, months = cron.minutes, cron.hours, cron.months
    while True:
        if moment.year > limit_year:
            raise CronError(_NEVER)
        if moment.month not in months:
            year, month = (moment.year + 1, 1) if moment.month == 12 else (moment.year, moment.month + 1)
            moment = datetime(year, month, 1)
        elif not cron.matches_day(moment.day, moment.isoweekday() % 7):
            moment = datetime(moment.year, moment.month, moment.day) + _DAY
        elif moment.hour not in hours:
            index = bisect_left(hours, moment.hour)
            if index < len(hours):
                moment = moment.replace(hour=hours[index], minute=0)
            else:
                moment = datetime(moment.year, moment.month, moment.day) + _DAY
        elif moment.minute not in minutes:
            index = bisect_left(minutes, moment.minute)
            if index < len(minutes):
                moment = moment.replace(minute=minutes[index])
            else:
                moment = moment.replace(minute=0) + _HOUR
        else:
            return moment


def _prev_at_or_before(cron, moment, limit_year):
    """The last fire time at or before ``moment`` (a whole minute)."""
    minutes, hours, months = cron.minutes, cron.hours, cron.months
    while True:
        if moment.year < limit_year:
            raise CronError(_NEVER)
        if moment.month not in months:
            moment = datetime(moment.year, moment.month, 1) - _MINUTE
        elif not cron.matches_day(moment.day, moment.isoweekday() % 7):
            moment = datetime(moment.year, moment.month, moment.day) - _MINUTE
        elif moment.hour not in hours:
            index = bisect_right(hours, moment.hour) - 1
            if index >= 0:
                moment = moment.replace(hour=hours[index], minute=minutes[-1])
            else:
                moment = datetime(moment.year, moment.month, moment.day) - _MINUTE
        elif moment.minute not in minutes:
            index = bisect_right(minutes, moment.minute) - 1
            if index >= 0:
                moment = moment.replace(minute=minutes[index])
            else:
                moment = moment.replace(minute=0) - _MINUTE
        else:
            return moment


def next_fire(expr_or_cron, after):
    """The first fire time strictly later than ``after``."""
    cron = _as_cron(expr_or_cron)
    _check_naive(after, "after")
    try:
        start = after.replace(second=0, microsecond=0) + _MINUTE
        return _next_at_or_after(cron, start, after.year + _CYCLE_YEARS)
    except (OverflowError, ValueError) as error:
        if isinstance(error, CronError):
            raise
        raise CronError(_OUT_OF_RANGE) from error


def prev_fire(expr_or_cron, before):
    """The last fire time strictly earlier than ``before``."""
    cron = _as_cron(expr_or_cron)
    _check_naive(before, "before")
    try:
        start = before.replace(second=0, microsecond=0)
        if start == before:
            start -= _MINUTE
        return _prev_at_or_before(cron, start, before.year - _CYCLE_YEARS)
    except (OverflowError, ValueError) as error:
        if isinstance(error, CronError):
            raise
        raise CronError(_OUT_OF_RANGE) from error


def fires_between(expr_or_cron, start, end):
    """Every fire time ``t`` with ``start <= t < end``, ascending."""
    cron = _as_cron(expr_or_cron)
    _check_naive(start, "start")
    _check_naive(end, "end")
    if end < start:
        raise ValueError("end is earlier than start")
    if end == start:
        return []
    fires = []
    try:
        moment = start.replace(second=0, microsecond=0)
        if moment < start:
            moment += _MINUTE
        moment = _next_at_or_after(cron, moment, start.year + _CYCLE_YEARS)
        while moment < end:
            fires.append(moment)
            moment = _next_at_or_after(cron, moment + _MINUTE, moment.year + _CYCLE_YEARS)
    except (CronError, OverflowError, ValueError):
        # Either the expression never fires (no fires at all) or the datetime
        # range ends: the fires collected so far are the answer.
        pass
    return fires
