"""Range parsing and matching (npm-style subset)."""
import operator
import re

from .version import Version

_OPS = {
    "<": operator.lt, "<=": operator.le, ">": operator.gt,
    ">=": operator.ge, "=": operator.eq,
}
_WILDCARDS = ("x", "X", "*")
_NUM_RE = re.compile(r"0|[1-9][0-9]*")
_OP_RE = re.compile(r"(<=|>=|<|>|=|\^|~)?(.*)", re.DOTALL)

# Lowest possible version: "< _LOWEST" matches nothing.
_LOWEST = Version(0, 0, 0, (0,))
_NOTHING = ("<", _LOWEST)


def _below(major, minor=0, patch=0):
    """Exclusive upper bound that also excludes prereleases of the bound."""
    return ("<", Version(major, minor, patch, (0,)))


class _Set:
    """A comparator set: bounds that must all hold plus prerelease anchors."""

    def __init__(self):
        self.bounds = []      # (op, Version)
        self.anchors = set()  # (major, minor, patch) of user-written prereleases

    def add(self, op, version):
        self.bounds.append((op, version))

    def note_user(self, version):
        if version.prerelease:
            self.anchors.add((version.major, version.minor, version.patch))

    def matches(self, v):
        if v.prerelease and (v.major, v.minor, v.patch) not in self.anchors:
            return False
        return all(_OPS[op](v, bound) for op, bound in self.bounds)


def _parse_partial(text):
    """Return (parts, full): the leading numbers given (wildcards and
    omissions dropped) and the Version if all three were given."""
    if text in _WILDCARDS:
        return [], None
    if "-" in text or "+" in text:
        v = Version.parse(text)  # prerelease/build need a full version
        return [v.major, v.minor, v.patch], v
    pieces = text.split(".")
    if len(pieces) > 3:
        raise ValueError(f"invalid version: {text!r}")
    parts, wild = [], False
    for p in pieces:
        if p in _WILDCARDS:
            wild = True
        elif wild or not _NUM_RE.fullmatch(p):
            raise ValueError(f"invalid version: {text!r}")
        else:
            parts.append(int(p))
    full = Version(*parts) if len(parts) == 3 else None
    return parts, full


def _fill(parts):
    return Version(*(parts + [0] * (3 - len(parts))))


def _next_bound(parts):
    """Exclusive upper bound covering everything matching the partial."""
    if len(parts) == 1:
        return _below(parts[0] + 1)
    return _below(parts[0], parts[1] + 1)


def _add_plain(s, op, text):
    parts, full = _parse_partial(text)
    if full is not None:
        s.add(op or "=", full)
        s.note_user(full)
    elif op in ("", "="):
        if parts:
            s.add(">=", _fill(parts))
            s.add(*_next_bound(parts))
    elif op == ">=":
        if parts:
            s.add(">=", _fill(parts))
    elif op == "<=":
        if parts:
            s.add(*_next_bound(parts))
    elif not parts:  # < * and > * match nothing
        s.add(*_NOTHING)
    elif op == ">":
        s.add(">=", _fill(parts[:-1] + [parts[-1] + 1]))
    else:  # "<"
        low = _fill(parts)
        s.add(*_below(low.major, low.minor, low.patch))


def _add_caret_tilde(s, op, text):
    v = Version.parse(text)
    s.add(">=", v)
    s.note_user(v)
    if op == "~":
        s.add(*_below(v.major, v.minor + 1))
    elif v.major > 0:
        s.add(*_below(v.major + 1))
    elif v.minor > 0:
        s.add(*_below(0, v.minor + 1))
    else:
        s.add(*_below(0, 0, v.patch + 1))


def _parse_hyphen(a, b):
    s = _Set()
    parts, full = _parse_partial(a)
    if parts:
        lo = full or _fill(parts)
        s.add(">=", lo)
        s.note_user(lo)
    parts, full = _parse_partial(b)
    if full is not None:
        s.add("<=", full)
        s.note_user(full)
    elif parts:
        s.add(*_next_bound(parts))
    return s


def _parse_set(text):
    tokens = text.split()
    if "-" in tokens:
        if len(tokens) != 3 or tokens[1] != "-":
            raise ValueError(f"invalid hyphen range: {text!r}")
        return _parse_hyphen(tokens[0], tokens[2])
    s = _Set()
    for tok in tokens:
        op, rest = _OP_RE.fullmatch(tok).groups()
        op = op or ""
        if not rest:
            raise ValueError(f"invalid comparator: {tok!r}")
        if op in ("^", "~"):
            _add_caret_tilde(s, op, rest)
        else:
            _add_plain(s, op, rest)
    return s


def parse_range(text):
    if not isinstance(text, str):
        raise ValueError(f"invalid range: {text!r}")
    return [_parse_set(part) for part in text.split("||")]


def satisfies(version, range):
    v = version if isinstance(version, Version) else Version.parse(version)
    return any(s.matches(v) for s in parse_range(range))


def max_satisfying(versions, range):
    sets = parse_range(range)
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
    return sorted(versions, key=Version.parse)
