"""Parsing of cron expressions into a `Cron` object."""
import re

__all__ = ["Cron", "CronError"]


class CronError(ValueError):
    """Raised for invalid cron expressions or unsatisfiable searches."""


_MACROS = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}

_MONTHS = {n: i for i, n in enumerate(
    "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split(), 1)}
_DAYS = {n: i for i, n in enumerate("SUN MON TUE WED THU FRI SAT".split())}

# (label, lowest, highest, names)
_FIELDS = (
    ("minute", 0, 59, {}),
    ("hour", 0, 23, {}),
    ("day of month", 1, 31, {}),
    ("month", 1, 12, _MONTHS),
    ("day of week", 0, 7, _DAYS),
)

_NUM = re.compile(r"[0-9]+", re.ASCII)
_SEP = re.compile(r"[ \t]+")


def _value(text, label, lo, hi, names):
    if _NUM.fullmatch(text):
        n = int(text)
    elif text.upper() in names:
        n = names[text.upper()]
    else:
        raise CronError(f"invalid value {text!r} in {label} field")
    if not lo <= n <= hi:
        raise CronError(f"{label} value {n} out of range {lo}-{hi}")
    return n


def _parse_field(text, label, lo, hi, names):
    values = set()
    for item in text.split(","):
        base, slash, step_text = item.partition("/")
        step = 1
        if slash:
            if not _NUM.fullmatch(step_text) or int(step_text) < 1:
                raise CronError(f"invalid step {step_text!r} in {label} field")
            step = int(step_text)
        if base == "*":
            start, end = lo, (6 if label == "day of week" else hi)
        elif "-" in base:
            a, _, b = base.partition("-")
            start = _value(a, label, lo, hi, names)
            end = _value(b, label, lo, hi, names)
            if start > end:
                raise CronError(f"reversed range {base!r} in {label} field")
        else:
            start = _value(base, label, lo, hi, names)
            end = hi if slash else start
        values.update(range(start, end + 1, step))
    if 7 in values and label == "day of week":
        values.discard(7)
        values.add(0)
    return tuple(sorted(values))


class Cron:
    """A parsed five-field cron expression."""

    def __init__(self, expr):
        if not isinstance(expr, str):
            raise CronError("cron expression must be a string")
        text = expr.strip()
        expanded = text
        if text.startswith("@"):
            expanded = _MACROS.get(text.lower())
            if expanded is None:
                raise CronError(f"unknown macro {text!r}")
        parts = _SEP.split(expanded)
        if len(parts) != len(_FIELDS):
            raise CronError(f"expected 5 fields, got {len(parts)}")
        parsed = [_parse_field(p, *f) for p, f in zip(parts, _FIELDS)]
        self._text = text
        self.minutes, self.hours, self.days, self.months, self.weekdays = parsed
        dom_star, dow_star = parts[2] == "*", parts[4] == "*"
        dom, dow = set(self.days), set(self.weekdays)
        self._matrix = tuple(
            tuple(
                True if dom_star and dow_star
                else (w in dow) if dom_star
                else (d in dom) if dow_star
                else (d in dom or w in dow)
                for w in range(7))
            for d in range(1, 32))

    def day_matches(self, day, weekday):
        """Day-rule check; weekday is 0-6 with Sunday = 0."""
        return self._matrix[day - 1][weekday]

    def _key(self):
        return (self.minutes, self.hours, self.months, self._matrix)

    def __eq__(self, other):
        return isinstance(other, Cron) and self._key() == other._key()

    def __hash__(self):
        return hash(self._key())

    def __str__(self):
        return self._text

    def __repr__(self):
        return f"Cron({self._text!r})"
