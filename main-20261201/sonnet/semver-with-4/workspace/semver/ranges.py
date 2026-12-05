"""Range parsing and matching (npm-style comparator sets)."""

import re

from .version import Version

_PART = r"0|[1-9][0-9]*|[xX*]"
_PARTIAL_RE = re.compile(
    rf"({_PART})(?:\.({_PART})(?:\.({_PART}))?)?", re.ASCII
)
_WS_RE = re.compile(r"[ \t\r\n\f\v]+")
_OP_RE = re.compile(r"(<=|>=|<|>|=)?(.*)", re.DOTALL)

# A primitive is (op, Version) with op in "<", "<=", ">", ">=", "=".
_NEVER = ("never", None)  # primitive that matches nothing


def _bound(major, minor, patch):
    """Exclusive upper bound ``<M.m.p-0``: below every prerelease of M.m.p."""
    return Version(major, minor, patch, (0,))


def _parse_partial(text):
    """Return the numeric components of a partial version, wildcards dropped.

    ``1.x.*`` -> ``[1]``, ``*`` -> ``[]``. Raise ValueError on bad input.
    """
    m = _PARTIAL_RE.fullmatch(text)
    if m is None:
        raise ValueError(f"invalid version in range: {text!r}")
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
    return nums


def _next_up(nums):
    """First version past everything matching the partial ``nums`` (1-2 long)."""
    if len(nums) == 1:
        return (nums[0] + 1, 0, 0)
    return (nums[0], nums[1] + 1, 0)


def _fill(nums):
    return tuple(nums) + (0,) * (3 - len(nums))


def _version_or_partial(text):
    """Return ``(full Version | None, partial numbers)``."""
    try:
        return Version.parse(text), None
    except ValueError:
        return None, _parse_partial(text)


def _comparator(op, text):
    """Expand ``op`` + a (possibly partial) version into primitives.

    Returns ``(primitives, user_versions)``; user_versions are the versions
    the user wrote in full (the only ones that can unlock prereleases).
    """
    full, nums = _version_or_partial(text)
    if full is not None:
        return [(op or "=", full)], [full]
    if not nums:  # lone wildcard
        return ([_NEVER] if op in ("<", ">") else []), []
    low = Version(*_fill(nums))
    nxt = _next_up(nums)
    if op in (None, "="):
        return [(">=", low), ("<", _bound(*nxt))], []
    if op == ">=":
        return [(">=", low)], []
    if op == ">":
        return [(">=", Version(*nxt))], []
    if op == "<":
        return [("<", _bound(*_fill(nums)))], []
    return [("<", _bound(*nxt))], []  # "<="


def _caret_tilde(sigil, text):
    try:
        v = Version.parse(text)
    except ValueError:
        raise ValueError(f"{sigil} requires a full version: {text!r}") from None
    if sigil == "~" or (v.major == 0 and v.minor > 0):
        upper = (v.major, v.minor + 1, 0)
    elif v.major > 0:
        upper = (v.major + 1, 0, 0)
    else:
        upper = (0, 0, v.patch + 1)
    return [(">=", v), ("<", _bound(*upper))], [v]


def _hyphen(low_text, high_text):
    prims, users = [], []
    full, nums = _version_or_partial(low_text)
    if full is not None:
        prims.append((">=", full))
        users.append(full)
    elif nums:
        prims.append((">=", Version(*_fill(nums))))
    full, nums = _version_or_partial(high_text)
    if full is not None:
        prims.append(("<=", full))
        users.append(full)
    elif nums:
        prims.append(("<", _bound(*_next_up(nums))))
    return prims, users


def _parse_token(token):
    if token[0] in "^~":
        return _caret_tilde(token[0], token[1:])
    op, text = _OP_RE.fullmatch(token).groups()
    return _comparator(op, text)


def _parse_set(text):
    tokens = [t for t in _WS_RE.split(text) if t]  # ASCII whitespace only
    if "-" in tokens:
        if len(tokens) != 3 or tokens[1] != "-":
            raise ValueError(f"invalid hyphen range: {text!r}")
        return _hyphen(tokens[0], tokens[2])
    prims, users = [], []
    for token in tokens:
        p, u = _parse_token(token)
        prims += p
        users += u
    return prims, users


_TESTS = {
    "=": lambda v, b: v == b,
    "<": lambda v, b: v < b,
    "<=": lambda v, b: v <= b,
    ">": lambda v, b: v > b,
    ">=": lambda v, b: v >= b,
}


class _ComparatorSet:
    def __init__(self, text):
        self.primitives, users = _parse_set(text)
        # MAJOR.MINOR.PATCH triples whose prereleases the user opted into.
        self.unlocked = {
            (v.major, v.minor, v.patch) for v in users if v.prerelease
        }

    def matches(self, v):
        if _NEVER in self.primitives:
            return False
        if v.prerelease and (v.major, v.minor, v.patch) not in self.unlocked:
            return False
        return all(_TESTS[op](v, bound) for op, bound in self.primitives)


class Range:
    """A parsed range: comparator sets joined by OR."""

    def __init__(self, text):
        if not isinstance(text, str):
            raise ValueError(f"range must be a string, got {type(text).__name__}")
        self._sets = [_ComparatorSet(part) for part in text.split("||")]

    def matches(self, version):
        return any(s.matches(version) for s in self._sets)


def satisfies(version, range):
    """Return True if ``version`` (Version or str) satisfies ``range``."""
    parsed = Range(range)
    if not isinstance(version, Version):
        version = Version.parse(version)
    return parsed.matches(version)


def max_satisfying(versions, range):
    """Highest version string satisfying ``range`` (as given), else None.

    Strings that are not valid versions are skipped.
    """
    parsed = Range(range)
    best, best_v = None, None
    for text in versions:
        try:
            v = Version.parse(text)
        except ValueError:
            continue
        if parsed.matches(v) and (best_v is None or v > best_v):
            best, best_v = text, v
    return best


def sort_versions(versions):
    """Return the version strings sorted ascending; ties keep input order."""
    return sorted(versions, key=Version.parse)
