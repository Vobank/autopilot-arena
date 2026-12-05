"""Range parsing and matching."""

import re
from functools import lru_cache

from .version import Version

_WILD = r"x|X|\*"
_PART = rf"{_WILD}|0|[1-9][0-9]*"
_PARTIAL_RE = re.compile(rf"({_PART})(?:\.({_PART})(?:\.({_PART}))?)?")
_OP_RE = re.compile(r"(<=|>=|<|>|=|\^|~)?(.*)", re.DOTALL)

# 0.0.0-0 is the lowest possible version, so "< _MIN" matches nothing.
_MIN = Version(0, 0, 0, (0,))


def _floor(major, minor, patch):
    """The `-0` bound: below every prerelease of major.minor.patch."""
    return Version(major, minor, patch, (0,))


def _parse_partial(text):
    """Parse a possibly partial version.

    Returns (nums, full): `full` is a Version for a complete version,
    otherwise `nums` holds the 0-2 specified leading numbers.
    """
    try:
        return None, Version.parse(text)
    except ValueError:
        pass
    m = _PARTIAL_RE.fullmatch(text)
    if m is None:
        raise ValueError(f"invalid version in range: {text!r}")
    nums, wild = [], False
    for part in m.groups():
        if part is None:
            break
        if part in ("x", "X", "*"):
            wild = True
        elif wild:
            raise ValueError(f"number after wildcard: {text!r}")
        else:
            nums.append(int(part))
    if len(nums) == 3:  # unreachable: a full version parsed above
        raise ValueError(f"invalid version in range: {text!r}")
    return nums, None


def _lower(nums):
    """Partial version with missing parts filled by zeros, as a tuple."""
    return tuple(nums) + (0,) * (3 - len(nums))


def _next(nums):
    """Start of the next major (1 number) or minor (2 numbers), as a tuple."""
    if len(nums) == 1:
        return (nums[0] + 1, 0, 0)
    return (nums[0], nums[1] + 1, 0)


class _Set:
    """A comparator set: AND of (op, Version) pairs plus prerelease gating."""

    def __init__(self):
        self.comparators = []
        self.pre_triples = set()  # major.minor.patch of user prerelease bounds

    def add(self, op, version, user=False):
        self.comparators.append((op, version))
        if user and version.prerelease:
            self.pre_triples.add((version.major, version.minor, version.patch))

    def matches(self, v):
        if v.prerelease and (v.major, v.minor, v.patch) not in self.pre_triples:
            return False
        for op, c in self.comparators:
            if op == "<":
                ok = v < c
            elif op == "<=":
                ok = v <= c
            elif op == ">":
                ok = v > c
            elif op == ">=":
                ok = v >= c
            else:
                ok = v == c
            if not ok:
                return False
        return True


def _add_comparator(s, op, nums, full):
    if full is not None:
        s.add(op or "=", full, user=True)
    elif not nums:  # wildcard only: any, except strict < and > match nothing
        if op in ("<", ">"):
            s.add("<", _MIN)
    elif op in (None, "="):
        s.add(">=", Version(*_lower(nums)))
        s.add("<", _floor(*_next(nums)))
    elif op == ">=":
        s.add(">=", Version(*_lower(nums)))
    elif op == ">":
        s.add(">=", Version(*_next(nums)))
    elif op == "<":
        s.add("<", _floor(*_lower(nums)))
    else:  # "<="
        s.add("<", _floor(*_next(nums)))


def _parse_hyphen(a, b):
    s = _Set()
    nums, full = _parse_partial(a)
    if full is not None:
        s.add(">=", full, user=True)
    elif nums:
        s.add(">=", Version(*_lower(nums)))
    nums, full = _parse_partial(b)
    if full is not None:
        s.add("<=", full, user=True)
    elif nums:
        s.add("<", _floor(*_next(nums)))
    return s


def _parse_token(s, token):
    op, rest = _OP_RE.fullmatch(token).groups()
    if op in ("^", "~"):
        v = Version.parse(rest)
        if op == "~":
            upper = _floor(v.major, v.minor + 1, 0)
        elif v.major > 0:
            upper = _floor(v.major + 1, 0, 0)
        elif v.minor > 0:
            upper = _floor(0, v.minor + 1, 0)
        else:
            upper = _floor(0, 0, v.patch + 1)
        s.add(">=", v, user=True)
        s.add("<", upper)
        return
    nums, full = _parse_partial(rest)
    _add_comparator(s, op, nums, full)


def _parse_set(text):
    tokens = text.split()
    if "-" in tokens:
        if len(tokens) != 3 or tokens[1] != "-":
            raise ValueError(f"invalid hyphen range: {text!r}")
        return _parse_hyphen(tokens[0], tokens[2])
    s = _Set()
    for token in tokens:
        _parse_token(s, token)
    return s


@lru_cache(maxsize=256)
def _parse_range(text):
    if not isinstance(text, str):
        raise ValueError(f"invalid range: {text!r}")
    return tuple(_parse_set(part) for part in text.split("||"))


def satisfies(version, range):
    """True if `version` (Version or str) satisfies `range`."""
    v = version if isinstance(version, Version) else Version.parse(version)
    return any(s.matches(v) for s in _parse_range(range))


def max_satisfying(versions, range):
    """Highest valid version string satisfying `range`, or None."""
    sets = _parse_range(range)
    best, best_v = None, None
    for text in versions:
        try:
            v = Version.parse(text)
        except ValueError:
            continue
        if (best_v is None or v > best_v) and any(s.matches(v) for s in sets):
            best, best_v = text, v
    return best


def sort_versions(versions):
    """Versions sorted ascending by precedence (stable)."""
    return sorted(versions, key=Version.parse)
