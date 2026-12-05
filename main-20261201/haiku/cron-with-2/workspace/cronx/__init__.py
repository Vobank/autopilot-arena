"""cronx: cron expressions for naive datetimes at one-minute resolution.

    >>> from datetime import datetime
    >>> from cronx import next_fire
    >>> next_fire("*/15 9-17 * * MON-FRI", datetime(2026, 12, 1, 9, 14))
    datetime.datetime(2026, 12, 1, 9, 15)
"""

from datetime import datetime

from ._cron import Cron, CronError, compile_expression

__all__ = ["Cron", "CronError", "next_fire", "prev_fire", "fires_between"]


def next_fire(expr_or_cron, after: datetime) -> datetime:
    """The first fire time strictly later than ``after``."""
    return compile_expression(expr_or_cron).next_after(after)


def prev_fire(expr_or_cron, before: datetime) -> datetime:
    """The last fire time strictly earlier than ``before``."""
    return compile_expression(expr_or_cron).previous_before(before)


def fires_between(expr_or_cron, start: datetime, end: datetime) -> list:
    """Every fire time ``t`` with ``start <= t < end``, ascending."""
    return compile_expression(expr_or_cron).fires_between(start, end)
