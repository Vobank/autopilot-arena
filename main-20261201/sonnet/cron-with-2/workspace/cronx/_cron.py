"""The Cron expression object."""
from ._errors import CronError
from ._parse import FIELDS, expand_macro, parse_field, split_fields


class Cron:
    """A parsed five-field cron expression (treat as immutable)."""

    __slots__ = ("_text", "minutes", "hours", "days", "months", "weekdays",
                 "_day_table", "_key", "can_fire")

    def __init__(self, expr):
        if not isinstance(expr, str):
            raise CronError(
                f"expression must be a string, not {type(expr).__name__}")
        text = expr.strip()
        parts = split_fields(expand_macro(text))
        minutes, hours, days, months, wdays = (
            parse_field(p, f) for p, f in zip(parts, FIELDS))
        self._text = text
        self.minutes = tuple(sorted(minutes))
        self.hours = tuple(sorted(hours))
        self.days = tuple(sorted(days))
        self.months = tuple(sorted(months))
        self.weekdays = tuple(sorted({w % 7 for w in wdays}))

        dom_star, dow_star = parts[2] == "*", parts[4] == "*"
        # _day_table[wd] is a bitmask over day-of-month: bit d set when day d
        # falling on weekday wd matches.
        table = []
        for wd in range(7):
            row = 0
            for dom in range(1, 32):
                in_dom, in_dow = dom in days, wd in self.weekdays
                if dom_star and dow_star:
                    ok = True
                elif dom_star:
                    ok = in_dow
                elif dow_star:
                    ok = in_dom
                else:
                    ok = in_dom or in_dow
                row |= ok << dom
            table.append(row)
        self._day_table = tuple(table)
        # Some real calendar day must match (Feb 29 exists in leap years).
        longest = {2: 29, 4: 30, 6: 30, 9: 30, 11: 30}
        any_day = 0
        for row in table:
            any_day |= row
        self.can_fire = any(
            any_day & ((1 << (longest.get(m, 31) + 1)) - 2) for m in self.months)
        self._key = (self.minutes, self.hours, self.months, self._day_table)

    def day_matches(self, dom: int, weekday: int) -> bool:
        """Day rule; `weekday` is 0-6 with Sunday = 0."""
        return bool(self._day_table[weekday] >> dom & 1)

    def __str__(self):
        return self._text

    def __repr__(self):
        return f"Cron({self._text!r})"

    def __eq__(self, other):
        if not isinstance(other, Cron):
            return NotImplemented
        return self._key == other._key

    def __hash__(self):
        return hash(self._key)
