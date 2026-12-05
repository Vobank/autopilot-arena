"""Parsing of cron expressions into expanded value sets."""
import re

from ._errors import CronError

MACROS = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}

_MONTHS = {n: i for i, n in enumerate(
    "jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}
_DAYS = {n: i for i, n in enumerate(
    "sun mon tue wed thu fri sat".split())}

# (name, low, high, names)
FIELDS = (
    ("minute", 0, 59, {}),
    ("hour", 0, 23, {}),
    ("day of month", 1, 31, {}),
    ("month", 1, 12, _MONTHS),
    ("day of week", 0, 7, _DAYS),
)

_ITEM = re.compile(
    r"(?P<a>\*|[0-9]+|[A-Za-z]{3})(?:-(?P<b>[0-9]+|[A-Za-z]{3}))?"
    r"(?:/(?P<s>[0-9]+))?", re.ASCII)
_SEPARATOR = re.compile(r"[ \t]+")


def expand_macro(expr: str) -> str:
    """Return the five-field form of `expr` (already stripped)."""
    if expr.startswith("@"):
        try:
            return MACROS[expr.lower()]
        except KeyError:
            raise CronError(f"unknown macro {expr!r}") from None
    return expr


def split_fields(expr: str) -> list:
    parts = _SEPARATOR.split(expr)
    if len(parts) != 5:
        raise CronError(f"expected 5 fields, got {len(parts)}")
    return parts


def _value(token, field):
    name, lo, hi, names = field
    if token[0] in "0123456789":
        if len(token.lstrip("0")) > 9:
            raise CronError(f"{name}: value {token!r} out of range {lo}-{hi}")
        value = int(token)
    else:
        try:
            value = names[token.lower()]
        except KeyError:
            raise CronError(f"{name}: invalid value {token!r}") from None
    if not lo <= value <= hi:
        raise CronError(f"{name}: value {token!r} out of range {lo}-{hi}")
    return value


def parse_field(text: str, field) -> frozenset:
    """Expand one field to a set of values (day of week: 7 stays 7)."""
    name, lo, hi, _ = field
    values = set()
    for item in text.split(","):
        m = _ITEM.fullmatch(item)
        if not m:
            raise CronError(f"{name}: invalid item {item!r}")
        a, b, s = m.group("a", "b", "s")
        step = None
        if s is not None:
            if len(s.lstrip("0")) > 9 or int(s) < 1:
                raise CronError(f"{name}: invalid step in {item!r}")
            step = int(s)
        if a == "*":
            if b is not None:
                raise CronError(f"{name}: invalid item {item!r}")
            start, end = lo, hi
            if step is None and name == "day of week":
                end = 6
        else:
            start = _value(a, field)
            if b is not None:
                end = _value(b, field)
                if start > end:
                    raise CronError(f"{name}: range {item!r} is reversed")
            else:
                end = hi if step is not None else start
        values.update(range(start, end + 1, step or 1))
    return frozenset(values)
