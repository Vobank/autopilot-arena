"""Finding fire times of a cron expression.

The search works a day at a time, skipping whole months that cannot match, and
uses a precomputed sorted list of minute-of-day values to find the time within
a matching day. The proleptic Gregorian calendar repeats exactly every 400 years
(146097 days), so a search that has covered one such cycle without a hit can
never hit: that is how impossible expressions are detected quickly.
"""

from __future__ import annotations

import calendar
from bisect import bisect_left, bisect_right
from datetime import date, datetime, time, timedelta
from typing import List, Optional, Union

from .expression import Cron, CronError

__all__ = ["fires_between", "next_fire", "prev_fire"]

_ONE_MINUTE = timedelta(minutes=1)
_CYCLE_DAYS = 146097
_MIN_ORDINAL = date.min.toordinal()
_MAX_ORDINAL = date.max.toordinal()
_LAST_MINUTE_OF_DAY = 23 * 60 + 59


def _as_cron(expr: Union[str, Cron]) -> Cron:
    return expr if isinstance(expr, Cron) else Cron(expr)


def _check_naive(value: datetime) -> None:
    if not isinstance(value, datetime):
        raise TypeError(f"expected datetime, not {type(value).__name__}")
    if value.tzinfo is not None:
        raise ValueError("naive datetime required (tzinfo must be None)")


def _floor_minute(value: datetime) -> datetime:
    return value.replace(second=0, microsecond=0)


def _time_of(minute_of_day: int) -> time:
    return time(minute_of_day // 60, minute_of_day % 60)


def _search_forward(cron: Cron, start: datetime, stop: Optional[datetime] = None) -> Optional[datetime]:
    """Return the first fire time t >= start (and t < stop, if given), else None.

    ``start`` must be minute-aligned. Without ``stop`` the search gives up after
    one calendar cycle, which is enough to conclude that nothing will ever fire.
    """
    last = min(start.toordinal() + _CYCLE_DAYS, _MAX_ORDINAL)
    if stop is not None:
        last = min(last, stop.toordinal())
    ordinal = start.toordinal()
    minute_of_day = start.hour * 60 + start.minute
    while ordinal <= last:
        day = date.fromordinal(ordinal)
        if cron._month_ok[day.month]:
            if cron._day_ok[day.day][day.isoweekday() % 7]:
                index = bisect_left(cron._times, minute_of_day)
                if index < len(cron._times):
                    found = datetime.combine(day, _time_of(cron._times[index]))
                    if stop is not None and found >= stop:
                        return None
                    return found
            ordinal += 1
        else:
            ordinal += calendar.monthrange(day.year, day.month)[1] - day.day + 1
        minute_of_day = 0
    return None


def _search_backward(cron: Cron, start: datetime) -> Optional[datetime]:
    """Return the last fire time t <= start, else None (one calendar cycle at most)."""
    ordinal = start.toordinal()
    first = max(ordinal - _CYCLE_DAYS, _MIN_ORDINAL)
    minute_of_day = start.hour * 60 + start.minute
    while ordinal >= first:
        day = date.fromordinal(ordinal)
        if cron._month_ok[day.month]:
            if cron._day_ok[day.day][day.isoweekday() % 7]:
                index = bisect_right(cron._times, minute_of_day) - 1
                if index >= 0:
                    return datetime.combine(day, _time_of(cron._times[index]))
            ordinal -= 1
        else:
            ordinal -= day.day  # last day of the previous month
        minute_of_day = _LAST_MINUTE_OF_DAY
    return None


def next_fire(expr: Union[str, Cron], after: datetime) -> datetime:
    """Return the first fire time strictly later than ``after``.

    Raises CronError if the expression never fires again, or if the next fire
    time would fall outside the ``datetime`` range.
    """
    cron = _as_cron(expr)
    _check_naive(after)
    try:
        start = _floor_minute(after) + _ONE_MINUTE
    except OverflowError:
        raise CronError(f"no fire time after {after}: beyond the datetime range") from None
    found = _search_forward(cron, start)
    if found is None:
        raise CronError(
            f"no fire time after {after}: {cron} never fires again "
            "or its next fire is beyond the datetime range"
        )
    return found


def prev_fire(expr: Union[str, Cron], before: datetime) -> datetime:
    """Return the last fire time strictly earlier than ``before``.

    Raises CronError if the expression never fired before ``before``, or if the
    result would fall outside the ``datetime`` range.
    """
    cron = _as_cron(expr)
    _check_naive(before)
    floor = _floor_minute(before)
    try:
        start = floor - _ONE_MINUTE if floor == before else floor
    except OverflowError:
        raise CronError(f"no fire time before {before}: beyond the datetime range") from None
    found = _search_backward(cron, start)
    if found is None:
        raise CronError(
            f"no fire time before {before}: {cron} never fires earlier "
            "or its previous fire is beyond the datetime range"
        )
    return found


def fires_between(expr: Union[str, Cron], start: datetime, end: datetime) -> List[datetime]:
    """Return every fire time t with ``start <= t < end``, in ascending order."""
    cron = _as_cron(expr)
    _check_naive(start)
    _check_naive(end)
    if end < start:
        raise ValueError("end must not be earlier than start")
    if end == start:
        return []
    try:
        cursor = start if start == _floor_minute(start) else _floor_minute(start) + _ONE_MINUTE
    except OverflowError:
        return []

    results: List[datetime] = []
    while True:
        found = _search_forward(cron, cursor, stop=end)
        if found is None:
            break
        results.append(found)
        try:
            cursor = found + _ONE_MINUTE
        except OverflowError:
            break
    return results
