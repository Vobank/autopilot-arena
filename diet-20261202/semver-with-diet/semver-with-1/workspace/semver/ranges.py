"""Range parsing and matching."""
import re

from .version import Version

# Sorts below every other version, so "< _LOWEST" matches nothing.
_LOWEST = Version(0, 0, 0, (0,))
_NOTHING = ("<", _LOWEST, False)
_NUMBER_RE = re.compile(r"0|[1-9][0-9]*")
_OP_RE = re.compile(r"(<=|>=|<|>|=)?(.*)", re.DOTALL)
_WILDCARDS = ("x", "X", "*")

# A comparator is (op, version, written): `written` marks bounds the user typed
# with a prerelease, as opposed to generated "-0" bounds.


def _partial(text):
    """Parse a possibly partial version into (numbers, full_version_or_None)."""
    if "-" in text or "+" in text:
        return [], Version.parse(text)  # prerelease/build only on a full version
    parts = text.split(".")
    if len(parts) > 3:
        raise ValueError(f"invalid version in range: {text!r}")
    nums = []
    wild = False
    for p in parts:
        if p in _WILDCARDS:
            wild = True
        elif wild or not _NUMBER_RE.fullmatch(p):
            raise ValueError(f"invalid version in range: {text!r}")
        else:
            nums.append(int(p))
    if len(nums) == 3:
        return nums, Version(*nums)
    return nums, None


def _bump(nums):
    """Exclusive upper bound `<next-0` for a partial (1 or 2 numbers)."""
    if len(nums) == 1:
        return Version(nums[0] + 1, 0, 0, (0,))
    return Version(nums[0], nums[1] + 1, 0, (0,))


def _floor(nums):
    return Version(*(nums + [0] * (3 - len(nums))))


def _full(text, what):
    try:
        return Version.parse(text)
    except ValueError:
        raise ValueError(f"{what} requires a full version, got {text!r}") from None


def _caret_upper(v):
    if v.major > 0:
        return Version(v.major + 1, 0, 0, (0,))
    if v.minor > 0:
        return Version(0, v.minor + 1, 0, (0,))
    return Version(0, 0, v.patch + 1, (0,))


def _lower(v):
    return (">=", v, bool(v.prerelease))


def _comparator(token):
    if token[0] == "^":
        v = _full(token[1:], "caret")
        return [_lower(v), ("<", _caret_upper(v), False)]
    if token[0] == "~":
        v = _full(token[1:], "tilde")
        return [_lower(v), ("<", Version(v.major, v.minor + 1, 0, (0,)), False)]
    op, text = _OP_RE.fullmatch(token).groups()
    nums, full = _partial(text)
    if full is not None:
        return [(op or "=", full, bool(full.prerelease))]
    if not nums:  # wildcard only
        return [_NOTHING] if op in ("<", ">") else []
    if op in (None, "="):
        return [(">=", _floor(nums), False), ("<", _bump(nums), False)]
    if op == ">=":
        return [(">=", _floor(nums), False)]
    if op == ">":
        return [(">=", _bump(nums), False)]
    if op == "<":
        v = _floor(nums)
        return [("<", Version(v.major, v.minor, v.patch, (0,)), False)]
    return [("<", _bump(nums), False)]  # <=


def _hyphen(low, high):
    lo_nums, lo_full = _partial(low)
    hi_nums, hi_full = _partial(high)
    out = []
    if lo_full is not None:
        out.append((">=", lo_full, bool(lo_full.prerelease)))
    elif lo_nums:
        out.append((">=", _floor(lo_nums), False))
    if hi_full is not None:
        out.append(("<=", hi_full, bool(hi_full.prerelease)))
    elif hi_nums:
        out.append(("<", _bump(hi_nums), False))
    return out


def _parse_set(text):
    tokens = text.split()
    if len(tokens) == 3 and tokens[1] == "-":
        return _hyphen(tokens[0], tokens[2])
    out = []
    for t in tokens:
        out.extend(_comparator(t))
    return out


_TESTS = {
    "<": lambda v, b: v < b,
    "<=": lambda v, b: v <= b,
    ">": lambda v, b: v > b,
    ">=": lambda v, b: v >= b,
    "=": lambda v, b: v == b,
}


def _set_matches(comparators, v):
    if not all(_TESTS[op](v, b) for op, b, _ in comparators):
        return False
    if v.prerelease:
        triple = (v.major, v.minor, v.patch)
        return any(w and (b.major, b.minor, b.patch) == triple for _, b, w in comparators)
    return True


class Range:
    """A parsed range: a list of comparator sets, any of which may match."""

    def __init__(self, text):
        if not isinstance(text, str):
            raise ValueError(f"range must be a string, got {type(text).__name__}")
        self.sets = [_parse_set(s) for s in text.split("||")]

    def test(self, version):
        return any(_set_matches(s, version) for s in self.sets)


def satisfies(version, range):
    """True if `version` (Version or str) is in `range`. Raises ValueError if either is invalid."""
    if not isinstance(version, Version):
        version = Version.parse(version)
    return Range(range).test(version)


def max_satisfying(versions, range):
    """Highest valid version string matching `range`, as given; None if none match."""
    rng = Range(range)
    best, best_v = None, None
    for s in versions:
        try:
            v = Version.parse(s)
        except ValueError:
            continue
        if rng.test(v) and (best_v is None or v > best_v):
            best, best_v = s, v
    return best


def sort_versions(versions):
    """Version strings sorted ascending by precedence (stable); ValueError on invalid."""
    return sorted(versions, key=Version.parse)
