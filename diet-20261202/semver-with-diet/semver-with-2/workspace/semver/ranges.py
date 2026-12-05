"""Range parsing and matching."""
import re

from .version import Version

_WILDCARDS = ("x", "X", "*")
_OPS = ("<=", ">=", "<", ">", "=")
_NUM_RE = re.compile(r"0|[1-9][0-9]*")
_HYPHEN_RE = re.compile(r"\s*(\S+)\s+-\s+(\S+)\s*")

_NEVER = ("never", None)


def _below(major, minor=0, patch=0):
    """Exclusive upper bound that also excludes prereleases of that version."""
    return Version(major, minor, patch, (0,))


def _parse_partial(text):
    """Return (leading numbers [0-3 of them], full Version or None)."""
    if "-" in text or "+" in text:
        v = Version.parse(text)
        return [v.major, v.minor, v.patch], v
    pieces = text.split(".")
    if len(pieces) > 3:
        raise ValueError(f"invalid version in range: {text!r}")
    nums = []
    wild = False
    for p in pieces:
        if p in _WILDCARDS:
            wild = True
        elif _NUM_RE.fullmatch(p) and not wild:
            nums.append(int(p))
        else:
            raise ValueError(f"invalid version in range: {text!r}")
    if len(nums) == 3:
        return nums, Version(*nums)
    return nums, None


def _comparators(op, parts, full):
    """Expand one operator + partial version into (op, Version) pairs."""
    n = len(parts)
    if n == 3:
        return [("=" if op == "" else op, full)]
    if n == 0:
        return [_NEVER] if op in ("<", ">") else []
    low = Version(*parts, *([0] * (3 - n)))
    nxt = (parts[0] + 1,) if n == 1 else (parts[0], parts[1] + 1)
    if op in ("", "="):
        return [(">=", low), ("<", _below(*nxt))]
    if op == ">=":
        return [(">=", low)]
    if op == ">":
        return [(">=", Version(*nxt, *([0] * (3 - len(nxt)))))]
    if op == "<":
        return [("<", _below(*parts))]
    return [("<", _below(*nxt))]  # "<="


def _pre_marks(v):
    """(major, minor, patch) of a user-written version that carries a prerelease."""
    return [(v.major, v.minor, v.patch)] if v is not None and v.prerelease else []


def _parse_comparator(token):
    """Return ([(op, Version)], user prerelease triples) for one token."""
    if token[0] in "^~":
        v = Version.parse(token[1:])
        if token[0] == "~":
            upper = _below(v.major, v.minor + 1)
        elif v.major:
            upper = _below(v.major + 1)
        elif v.minor:
            upper = _below(0, v.minor + 1)
        else:
            upper = _below(0, 0, v.patch + 1)
        return [(">=", v), ("<", upper)], _pre_marks(v)
    op = next((o for o in _OPS if token.startswith(o)), "")
    parts, full = _parse_partial(token[len(op):])
    return _comparators(op, parts, full), _pre_marks(full)


def _parse_hyphen(lo_text, hi_text):
    lo_parts, lo_full = _parse_partial(lo_text)
    hi_parts, hi_full = _parse_partial(hi_text)
    comps = _comparators(">=", lo_parts, lo_full) + _comparators("<=", hi_parts, hi_full)
    return comps, _pre_marks(lo_full) + _pre_marks(hi_full)


def _matches(op, bound, v):
    if op == "never":
        return False
    if op == "=":
        return v == bound
    if op == ">=":
        return v >= bound
    if op == ">":
        return v > bound
    if op == "<":
        return v < bound
    return v <= bound


class _Set:
    """One AND-set of comparators."""

    def __init__(self, text):
        self.comps, self.marks = [], []
        m = _HYPHEN_RE.fullmatch(text)
        if m:
            self.comps, self.marks = _parse_hyphen(m.group(1), m.group(2))
            return
        for token in text.split():
            comps, marks = _parse_comparator(token)
            self.comps += comps
            self.marks += marks

    def allows(self, v):
        if not all(_matches(op, b, v) for op, b in self.comps):
            return False
        if v.prerelease:
            return (v.major, v.minor, v.patch) in self.marks
        return True


def _parse_range(text):
    if not isinstance(text, str):
        raise ValueError(f"invalid range: {text!r}")
    return [_Set(part) for part in text.split("||")]


def satisfies(version, range):
    """True if `version` (Version or str) matches `range`. ValueError if either is invalid."""
    v = version if isinstance(version, Version) else Version.parse(version)
    return any(s.allows(v) for s in _parse_range(range))


def max_satisfying(versions, range):
    """Highest matching version string (as given), or None. Invalid strings are skipped."""
    sets = _parse_range(range)
    best, best_v = None, None
    for s in versions:
        try:
            v = Version.parse(s)
        except ValueError:
            continue
        if any(rs.allows(v) for rs in sets) and (best_v is None or v > best_v):
            best, best_v = s, v
    return best


def sort_versions(versions):
    """Strings sorted ascending by precedence; stable for equal precedence."""
    return sorted(versions, key=Version.parse)
