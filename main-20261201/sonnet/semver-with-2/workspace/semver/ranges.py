"""Range parsing and matching (npm-style comparator sets)."""

import operator
import re

from .version import Version

_OPS = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge, "=": operator.eq}
_PARTIAL_RE = re.compile(
    r"(0|[1-9][0-9]*|[xX*])(?:\.(0|[1-9][0-9]*|[xX*])(?:\.(0|[1-9][0-9]*|[xX*]))?)?",
    re.ASCII,
)
_OP_RE = re.compile(r"(<=|>=|<|>|=|\^|~)?(.*)", re.DOTALL)

# Lowest possible version: "<0.0.0-0" matches nothing.
_FLOOR = Version(0, 0, 0, (0,))


def _below(major, minor, patch):
    """Exclusive upper bound that skips every prerelease of the given triple."""
    return ("<", Version(major, minor, patch, (0,)))


def _partial(text):
    """Parse a possibly partial version: returns (numbers, full_version_or_None).

    `numbers` lists the leading specified parts (wildcards and everything after are dropped).
    """
    try:
        return [], Version.parse(text)
    except ValueError:
        pass
    m = _PARTIAL_RE.fullmatch(text)
    if not m:
        raise ValueError(f"invalid range version: {text!r}")
    nums = []
    wild = False
    for part in m.groups():
        if part is None:
            continue
        if part in ("x", "X", "*"):
            wild = True
        elif wild:
            raise ValueError(f"number after wildcard: {text!r}")
        else:
            nums.append(int(part))
    return nums, None


def _fill(nums):
    return tuple(nums) + (0,) * (3 - len(nums))


def _bump(nums):
    """The triple one step above a partial version (bump its last specified part)."""
    nums = list(nums)
    nums[-1] += 1
    return _fill(nums)


def _comparator(op, text):
    """Primitives for a comparator with an optional operator and a possibly partial version."""
    nums, full = _partial(text)
    if full is not None:
        return [(op or "=", full)]
    if not nums:  # wildcard only
        return [("<", _FLOOR)] if op in ("<", ">") else []
    lo = Version(*_fill(nums))
    if op in (None, "="):
        return [(">=", lo), _below(*_bump(nums))]
    if op == ">=":
        return [(">=", lo)]
    if op == ">":
        return [(">=", Version(*_bump(nums)))]
    if op == "<":
        return [_below(*_fill(nums))]
    return [_below(*_bump(nums))]  # "<="


def _caret_tilde(sign, text):
    v = Version.parse(text)
    if sign == "~":
        upper = (v.major, v.minor + 1, 0)
    elif v.major:
        upper = (v.major + 1, 0, 0)
    elif v.minor:
        upper = (0, v.minor + 1, 0)
    else:
        upper = (0, 0, v.patch + 1)
    return [(">=", v), _below(*upper)]


def _hyphen(low, high):
    lnums, lfull = _partial(low)
    hnums, hfull = _partial(high)
    prims = []
    if lfull is not None:
        prims.append((">=", lfull))
    elif lnums:
        prims.append((">=", Version(*_fill(lnums))))
    if hfull is not None:
        prims.append(("<=", hfull))
    elif hnums:
        prims.append(_below(*_bump(hnums)))
    return prims


class _ComparatorSet:
    def __init__(self, text):
        tokens = text.split()
        if "-" in tokens:
            if len(tokens) != 3 or tokens[1] != "-":
                raise ValueError(f"invalid hyphen range: {text!r}")
            self.primitives = _hyphen(tokens[0], tokens[2])
            written = [tokens[0], tokens[2]]
        else:
            self.primitives = []
            written = []
            for tok in tokens:
                m = _OP_RE.fullmatch(tok)
                op, rest = m.group(1), m.group(2)
                if op in ("^", "~"):
                    self.primitives += _caret_tilde(op, rest)
                else:
                    self.primitives += _comparator(op, rest)
                written.append(rest)
        # (major, minor, patch) of every user-written version carrying a prerelease.
        self.prerelease_triples = set()
        for w in written:
            try:
                v = Version.parse(w)
            except ValueError:
                continue
            if v.prerelease:
                self.prerelease_triples.add((v.major, v.minor, v.patch))

    def matches(self, version):
        if not all(_OPS[op](version, bound) for op, bound in self.primitives):
            return False
        if version.prerelease:
            return (version.major, version.minor, version.patch) in self.prerelease_triples
        return True


class Range:
    def __init__(self, text):
        if not isinstance(text, str):
            raise ValueError("range must be a string")
        self.sets = [_ComparatorSet(part) for part in text.split("||")]

    def matches(self, version):
        return any(s.matches(version) for s in self.sets)


def satisfies(version, range):
    """True if `version` (Version or str) satisfies `range`. Raises ValueError on invalid input."""
    v = version if isinstance(version, Version) else Version.parse(version)
    return Range(range).matches(v)


def max_satisfying(versions, range):
    """Highest valid version string satisfying `range`, as given, or None."""
    rng = Range(range)
    best, best_v = None, None
    for s in versions:
        try:
            v = Version.parse(s)
        except ValueError:
            continue
        if rng.matches(v) and (best_v is None or v > best_v):
            best, best_v = s, v
    return best


def sort_versions(versions):
    """Strings sorted ascending by precedence; stable for equal precedence."""
    return sorted(versions, key=Version.parse)
