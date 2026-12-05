"""Range parsing and matching (npm-style comparator sets)."""

import operator
import re
from functools import lru_cache

from .version import Version

_OP_RE = re.compile(r"(<=|>=|<|>|=)?(.*)", re.DOTALL)
_NUM_RE = re.compile(r"0|[1-9][0-9]*")
_WILDCARDS = ("x", "X", "*")

_COMPARE = {
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
    "=": operator.eq,
}

# A comparator is (op, Version, user). ``user`` is True when the user wrote a prerelease in it,
# which unlocks prereleases of that same major.minor.patch. Generated bounds have user=False.
# NEVER is a comparator that matches nothing.
_NEVER = ("never", None, False)


def _cmp(op, version, user=False):
    return (op, version, user)


def _below(major, minor=0, patch=0):
    """Exclusive bound ``<M.m.p-0``: rejects M.m.p and all of its prereleases."""
    return _cmp("<", Version(major, minor, patch, (0,)))


def _parse_partial(text):
    """Return (numbers, full): up to three leading ints with the rest wildcards, or a full Version."""
    if "-" in text or "+" in text:
        return None, Version.parse(text)  # prerelease/build only allowed on a full version
    parts = text.split(".")
    numbers = []
    wild = False
    for part in parts:
        if part in _WILDCARDS:
            wild = True
        elif wild or not _NUM_RE.fullmatch(part):
            raise ValueError(f"invalid version in range: {text!r}")
        else:
            numbers.append(int(part))
    if len(parts) > 3:
        raise ValueError(f"invalid version in range: {text!r}")
    return numbers, None


def _pad(numbers):
    return Version(*numbers, *([0] * (3 - len(numbers))))


def _bump(numbers):
    return numbers[:-1] + [numbers[-1] + 1]


def _operator(op, numbers, full):
    if full is not None:
        return [_cmp(op, full, bool(full.prerelease))]
    n = len(numbers)
    if n == 3:
        return [_cmp(op, _pad(numbers))]
    if n == 0:  # any version
        return [_NEVER] if op in ("<", ">") else []
    lower, upper = _pad(numbers), _pad(_bump(numbers))
    if op == "=":
        return [_cmp(">=", lower), _below(upper.major, upper.minor, upper.patch)]
    if op == ">=":
        return [_cmp(">=", lower)]
    if op == ">":
        return [_cmp(">=", upper)]
    if op == "<":
        return [_below(lower.major, lower.minor, lower.patch)]
    return [_below(upper.major, upper.minor, upper.patch)]  # "<="


def _parse_comparator(token):
    if token[0] in "^~":
        return _parse_caret_tilde(token[0], token[1:])
    op, rest = _OP_RE.fullmatch(token).groups()
    if not rest:
        raise ValueError(f"invalid comparator: {token!r}")
    numbers, full = _parse_partial(rest)
    return _operator(op or "=", numbers, full)


def _parse_caret_tilde(kind, text):
    full = Version.parse(text)  # a full version is required
    lower = _cmp(">=", full, bool(full.prerelease))
    if kind == "^" and full.major > 0:
        upper = _below(full.major + 1)
    elif kind == "^" and full.minor == 0:
        upper = _below(0, 0, full.patch + 1)
    else:
        upper = _below(full.major, full.minor + 1)
    return [lower, upper]


def _parse_hyphen(low_text, high_text):
    low_nums, low_full = _parse_partial(low_text)
    high_nums, high_full = _parse_partial(high_text)
    comparators = []
    if low_full is not None:
        comparators.append(_cmp(">=", low_full, bool(low_full.prerelease)))
    elif low_nums:
        comparators.append(_cmp(">=", _pad(low_nums)))
    if high_full is not None:
        comparators.append(_cmp("<=", high_full, bool(high_full.prerelease)))
    elif len(high_nums) == 3:
        comparators.append(_cmp("<=", _pad(high_nums)))
    elif high_nums:
        top = _pad(_bump(high_nums))
        comparators.append(_below(top.major, top.minor, top.patch))
    return comparators


def _parse_set(text):
    tokens = text.split()
    if "-" in tokens:
        if len(tokens) != 3 or tokens[1] != "-":
            raise ValueError(f"invalid hyphen range: {text!r}")
        return _parse_hyphen(tokens[0], tokens[2])
    comparators = []
    for token in tokens:
        comparators.extend(_parse_comparator(token))
    return comparators


@lru_cache(maxsize=256)
def _parse_range(text):
    return tuple(tuple(_parse_set(part)) for part in text.split("||"))


def _compiled(range_text):
    if not isinstance(range_text, str):
        raise ValueError("range must be a string")
    return _parse_range(range_text)


def _set_matches(version, comparators):
    for op, bound, _ in comparators:
        if bound is None or not _COMPARE[op](version, bound):
            return False
    if not version.prerelease:
        return True
    triple = (version.major, version.minor, version.patch)
    return any(
        user and (bound.major, bound.minor, bound.patch) == triple
        for _, bound, user in comparators
    )


def _matches(version, sets):
    return any(_set_matches(version, s) for s in sets)


def satisfies(version, range):
    """True if ``version`` (a Version or a string) satisfies ``range``."""
    sets = _compiled(range)
    if not isinstance(version, Version):
        version = Version.parse(version)
    return _matches(version, sets)


def max_satisfying(versions, range):
    """The highest valid version string in ``versions`` satisfying ``range``, or None."""
    sets = _compiled(range)
    best, best_version = None, None
    for text in versions:
        try:
            v = Version.parse(text)
        except ValueError:
            continue
        if (best_version is None or v > best_version) and _matches(v, sets):
            best, best_version = text, v
    return best
