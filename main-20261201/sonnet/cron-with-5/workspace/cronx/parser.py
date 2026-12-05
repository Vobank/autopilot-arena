"""Parsing of cron expressions into expanded field value sets."""
import re

from .errors import CronError

MACROS = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}

MONTH_NAMES = {n: i for i, n in enumerate(
    "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split(), 1)}
DAY_NAMES = {n: i for i, n in enumerate("SUN MON TUE WED THU FRI SAT".split())}

# name, low, high, names, range covered by a bare "*"
FIELDS = (
    ("minute", 0, 59, {}, (0, 59)),
    ("hour", 0, 23, {}, (0, 23)),
    ("day of month", 1, 31, {}, (1, 31)),
    ("month", 1, 12, MONTH_NAMES, (1, 12)),
    ("day of week", 0, 7, DAY_NAMES, (0, 6)),
)

_NUM = re.compile(r"[0-9]{1,9}")  # ASCII digits only; longer is out of range anyway


def _value(tok, spec):
    name, lo, hi, names, _ = spec
    if _NUM.fullmatch(tok):
        v = int(tok)
    elif tok.isascii() and tok.upper() in names:
        v = names[tok.upper()]
    else:
        raise CronError(f"invalid value {tok!r} in {name} field")
    if not lo <= v <= hi:
        raise CronError(f"{name} value {v} out of range {lo}-{hi}")
    return v


def _item(item, spec):
    name, _, hi, _, star = spec
    base, sep, step_s = item.partition("/")
    step = 1
    if sep:
        if not _NUM.fullmatch(step_s) or int(step_s) < 1:
            raise CronError(f"invalid step {step_s!r} in {name} field")
        step = int(step_s)
    if base == "*":
        a, b = star
    elif "-" in base:
        parts = base.split("-")
        if len(parts) != 2:
            raise CronError(f"invalid range {base!r} in {name} field")
        a, b = _value(parts[0], spec), _value(parts[1], spec)
        if a > b:
            raise CronError(f"descending range {base!r} in {name} field")
    else:
        a = _value(base, spec)
        b = hi if sep else a
    return range(a, b + 1, step)


def _field(text, spec):
    values = set()
    for item in text.split(","):
        values.update(_item(item, spec))
    return values


def parse(expr):
    """Return (stripped text, five expanded value sets, (dom restricted, dow restricted))."""
    if not isinstance(expr, str):
        raise CronError("cron expression must be a string")
    text = expr.strip()
    body = text
    if text.startswith("@"):
        body = MACROS.get(text.lower())
        if body is None:
            raise CronError(f"unknown macro {text!r}")
    fields = re.split(r"[ \t]+", body)
    if len(fields) != len(FIELDS):
        raise CronError(f"expected 5 fields, got {len(fields)}")
    sets = [_field(f, spec) for f, spec in zip(fields, FIELDS)]
    sets[4] = {v % 7 for v in sets[4]}
    return text, sets, (fields[2] != "*", fields[4] != "*")
