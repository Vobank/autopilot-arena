"""Range parsing and matching: satisfies, max_satisfying, sort_versions."""

import operator
import re

from .version import Version

_OPS = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge, "=": operator.eq}
_WILDCARDS = ("*", "x", "X")
_NUM_RE = re.compile(r"0|[1-9][0-9]*")
_OP_RE = re.compile(r"(<=|>=|<|>|=)?(.*)", re.DOTALL)

# The lowest possible version: "< _FLOOR" is a bound nothing can satisfy.
_FLOOR = Version(0, 0, 0, (0,))
_NOTHING = ("<", _FLOOR)


def _parse_partial(text):
    """Parse '1', '1.2', '1.x', '*' or a full version into (nums, full).

    nums is a list of 0-3 ints (a wildcard ends it); full is a Version when
    all three numbers are given (prerelease/build allowed only then).
    """
    if text in _WILDCARDS:
        return [], None
    if "-" in text or "+" in text:
        full = Version.parse(text)
        return [full.major, full.minor, full.patch], full
    parts = text.split(".")
    nums, wild = [], False
    for p in parts:
        if p in _WILDCARDS:
            wild = True
        elif wild or not _NUM_RE.fullmatch(p):
            raise ValueError(f"invalid range version: {text!r}")
        else:
            nums.append(int(p))
    if len(parts) > 3:
        raise ValueError(f"invalid range version: {text!r}")
    if len(nums) == 3:
        return nums, Version(*nums)
    return nums, None


def _fill(nums):
    return Version(*(nums + [0] * (3 - len(nums))))


def _next(nums):
    """First version of the next partial step: [1] -> 2.0.0, [1, 2] -> 1.3.0."""
    return Version(*(nums[:-1] + [nums[-1] + 1] + [0] * (3 - len(nums))))


def _below(v):
    """Exclusive upper bound that also excludes prereleases of v."""
    return ("<", Version(v.major, v.minor, v.patch, (0,)))


def _comparator(op, nums, full):
    """Primitives (operator, Version) for an operator plus a possibly partial version."""
    if full is not None:
        return [(op or "=", full)]
    if not nums:  # wildcard
        return [_NOTHING] if op in ("<", ">") else []
    lo = _fill(nums)
    hi = _below(_next(nums))
    if op in ("", "="):
        return [(">=", lo), hi]
    if op == ">=":
        return [(">=", lo)]
    if op == ">":
        return [(">=", _next(nums))]
    if op == "<":
        return [_below(lo)]
    return [hi]  # "<="


def _caret_tilde(sign, v):
    if sign == "~":
        hi = Version(v.major, v.minor + 1, 0, (0,))
    elif v.major:
        hi = Version(v.major + 1, 0, 0, (0,))
    elif v.minor:
        hi = Version(0, v.minor + 1, 0, (0,))
    else:
        hi = Version(0, 0, v.patch + 1, (0,))
    return [(">=", v), ("<", hi)]


def _parse_hyphen(a, b):
    nums_a, full_a = _parse_partial(a)
    nums_b, full_b = _parse_partial(b)
    prims = []
    if nums_a:
        prims.append((">=", full_a or _fill(nums_a)))
    if full_b is not None:
        prims.append(("<=", full_b))
    elif nums_b:
        prims.append(_below(_next(nums_b)))
    return prims, [f for f in (full_a, full_b) if f is not None]


def _parse_set(text):
    """Return (primitives, user-written full versions) for one comparator set."""
    tokens = text.split()
    if "-" in tokens:
        if len(tokens) != 3 or tokens[1] != "-":
            raise ValueError(f"invalid hyphen range: {text!r}")
        prims, fulls = _parse_hyphen(tokens[0], tokens[2])
    else:
        prims, fulls = [], []
        for tok in tokens:
            if tok[0] in "^~":
                _, full = _parse_partial(tok[1:])
                if full is None:
                    raise ValueError(f"{tok[0]} requires a full version: {tok!r}")
                prims += _caret_tilde(tok[0], full)
            else:
                op, rest = _OP_RE.fullmatch(tok).groups()
                nums, full = _parse_partial(rest)
                prims += _comparator(op or "", nums, full)
            if full is not None:
                fulls.append(full)
    triples = {(f.major, f.minor, f.patch) for f in fulls if f.prerelease}
    return prims, triples


def _parse_range(text):
    if not isinstance(text, str):
        raise ValueError("range must be a string")
    return [_parse_set(s) for s in text.split("||")]


def _matches(v, parsed):
    for prims, triples in parsed:
        if v.prerelease and (v.major, v.minor, v.patch) not in triples:
            continue
        if all(_OPS[op](v, bound) for op, bound in prims):
            return True
    return False


def satisfies(version, range):
    """True if version (Version or str) matches the range; ValueError if invalid."""
    v = version if isinstance(version, Version) else Version.parse(version)
    return _matches(v, _parse_range(range))


def max_satisfying(versions, range):
    """Highest matching version string (as given), or None. Invalid strings are skipped."""
    parsed = _parse_range(range)
    best, best_v = None, None
    for s in versions:
        try:
            v = Version.parse(s)
        except ValueError:
            continue
        if _matches(v, parsed) and (best_v is None or v > best_v):
            best, best_v = s, v
    return best


def sort_versions(versions):
    """Strings sorted ascending by precedence; ties keep input order."""
    return sorted(versions, key=Version.parse)
