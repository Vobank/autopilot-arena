"""Fire-time search: next, previous and ranges.

The search jumps over whole months, days, hours and minutes that cannot
match, so it never scans minute by minute and stays fast for any year.
"""

from __future__ import annotations

import calendar
import functools
from bisect import bisect_left, bisect_right
from datetime import datetime, timedelta
from typing import List, Optional, Union

from ._parse import Cron, CronError

_MINUTE = timedelta(minutes=1)
_HOUR = timedelta(hours=1)
_DAY = timedelta(days=1)
_MIN_YEAR = 1
_MAX_YEAR = 9999


@functools.lru_cache(maxsize=256)
def _compile(expr: str) -> Cron:
    return Cron(expr)


def _cron_of(expr_or_cron: Union[str, Cron]) -> Cron:
    if isinstance(expr_or_cron, Cron):
        return expr_or_cron
    if isinstance(expr_or_cron, str):
        return _compile(expr_or_cron)
    raise TypeError(f"expected a cron expression or Cron, not {type(expr_or_cron).__name__}")


def _check_naive(moment: datetime) -> None:
    if not isinstance(moment, datetime):
        raise TypeError(f"expected datetime, not {type(moment).__name__}")
    if moment.tzinfo is not None:
        raise ValueError("naive datetime required: time zones are not supported")


def _weekday(moment: datetime) -> int:
    return (moment.weekday() + 1) % 7  # Sunday = 0


def _day_ok(c: Cron, moment: datetime) -> bool:
    return c._day_matches(moment.day, _weekday(moment))


def _ge(values: tuple, x: int) -> Optional[int]:
    index = bisect_left(values, x)
    return values[index] if index < len(values) else None


def _le(values: tuple, x: int) -> Optional[int]:
    index = bisect_right(values, x)
    return values[index - 1] if index else None


def _floor_minute(moment: datetime) -> datetime:
    return moment.replace(second=0, microsecond=0)


def _forward(c: Cron, t: datetime, limit: Optional[datetime]) -> Optional[datetime]:
    """Smallest fire time >= t (t on a minute boundary), or None if none before ``limit``
    or before the end of the datetime range."""
    try:
        while True:
            if limit is not None and t >= limit:
                return None
            year, month, day = t.year, t.month, t.day

            next_month = _ge(c.months, month)
            if next_month != month:
                if next_month is None:
                    if year >= _MAX_YEAR:
                        return None
                    year, next_month = year + 1, c.months[0]
                t = datetime(year, next_month, 1)
                continue

            if not _day_ok(c, t):
                t = datetime(year, month, day) + _DAY
                continue

            next_hour = _ge(c.hours, t.hour)
            if next_hour is None:
                t = datetime(year, month, day) + _DAY
                continue
            if next_hour != t.hour:
                t = datetime(year, month, day, next_hour)

            next_minute = _ge(c.minutes, t.minute)
            if next_minute is None:
                t = datetime(year, month, day, t.hour) + _HOUR
                continue
            t = t.replace(minute=next_minute)
            return t if limit is None or t < limit else None
    except OverflowError:
        return None


def _backward(c: Cron, t: datetime, limit: Optional[datetime]) -> Optional[datetime]:
    """Largest fire time <= t (t on a minute boundary), or None if none at or after ``limit``
    or before the start of the datetime range."""
    try:
        while True:
            if limit is not None and t < limit:
                return None
            year, month, day, hour = t.year, t.month, t.day, t.hour

            prev_month = _le(c.months, month)
            if prev_month != month:
                if prev_month is None:
                    if year <= _MIN_YEAR:
                        return None
                    year, prev_month = year - 1, c.months[-1]
                t = datetime(year, prev_month, calendar.monthrange(year, prev_month)[1], 23, 59)
                continue

            if not _day_ok(c, t):
                t = datetime(year, month, day) - _MINUTE
                continue

            prev_hour = _le(c.hours, hour)
            if prev_hour is None:
                t = datetime(year, month, day) - _MINUTE
                continue
            if prev_hour != hour:
                t = datetime(year, month, day, prev_hour, 59)

            prev_minute = _le(c.minutes, t.minute)
            if prev_minute is None:
                t = datetime(year, month, day, t.hour) - _MINUTE
                continue
            t = t.replace(minute=prev_minute)
            return t if limit is None or t >= limit else None
    except OverflowError:
        return None


def _next_minute(moment: datetime) -> Optional[datetime]:
    """The first minute boundary strictly after ``moment``, or None at the end of the range."""
    try:
        return _floor_minute(moment) + _MINUTE
    except OverflowError:
        return None


def _require_can_fire(c: Cron, expr_or_cron) -> None:
    if not c._can_fire:
        raise CronError(f"'{c}' never fires")


def next_fire(expr_or_cron: Union[str, Cron], after: datetime) -> datetime:
    """The first fire time strictly later than ``after``."""
    c = _cron_of(expr_or_cron)
    _check_naive(after)
    _require_can_fire(c, expr_or_cron)
    start = _next_minute(after)
    found = _forward(c, start, None) if start is not None else None
    if found is None:
        raise CronError(f"'{c}' has no fire time after {after} within the datetime range")
    return found


def prev_fire(expr_or_cron: Union[str, Cron], before: datetime) -> datetime:
    """The last fire time strictly earlier than ``before``."""
    c = _cron_of(expr_or_cron)
    _check_naive(before)
    _require_can_fire(c, expr_or_cron)
    candidate = _floor_minute(before)
    try:
        if candidate >= before:
            candidate -= _MINUTE
    except OverflowError:
        candidate = None
    found = _backward(c, candidate, None) if candidate is not None else None
    if found is None:
        raise CronError(f"'{c}' has no fire time before {before} within the datetime range")
    return found


def fires_between(expr_or_cron: Union[str, Cron], start: datetime, end: datetime) -> List[datetime]:
    """Every fire time ``t`` with ``start <= t < end``, ascending."""
    c = _cron_of(expr_or_cron)
    _check_naive(start)
    _check_naive(end)
    if end < start:
        raise ValueError("end must not be before start")
    if end == start or not c._can_fire:
        return []

    first = _floor_minute(start)
    if first != start:
        first = _next_minute(start)
        if first is None:
            return []

    result: List[datetime] = []
    t = _forward(c, first, end)
    while t is not None:
        result.append(t)
        following = _next_minute(t)
        if following is None:
            break
        t = _forward(c, following, end)
    return result
