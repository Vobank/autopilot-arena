"""Range parsing and matching (``satisfies``, ``max_satisfying``)."""

import re

from .version import Version

_WILDCARDS = ("x", "X", "*")
_OPERATORS = ("<=", ">=", "<", ">", "=")
_NUM_RE = re.compile(r"0|[1-9][0-9]*", re.ASCII)

# A comparator is an (operator, Version) pair; the pseudo-operator "never"
# matches nothing.
_NEVER = ("never", None)


def _below(major, minor, patch):
    """Exclusive upper bound ``<V-0``: the lowest prerelease of a version."""
    return ("<", Version(major, minor, patch, (0,)))


class _Partial:
    """A possibly partial version: ``parts`` holds the leading numbers only."""

    def __init__(self, parts, full=None):
        self.parts = parts
        self.full = full  # the Version when all three numbers were given

    def padded(self):
        return tuple(self.parts) + (0,) * (3 - len(self.parts))


def _parse_partial(text):
    if text == "":
        raise ValueError("missing version")
    if "-" in text or "+" in text:
        full = Version.parse(text)  # prerelease/build need a full version
        return _Partial([full.major, full.minor, full.patch], full)
    pieces = text.split(".")
    if len(pieces) > 3:
        raise ValueError(f"invalid version: {text!r}")
    parts = []
    wildcard_seen = False
    for piece in pieces:
        if piece in _WILDCARDS:
            wildcard_seen = True
        elif _NUM_RE.fullmatch(piece) and not wildcard_seen:
            parts.append(int(piece))
        else:
            raise ValueError(f"invalid version: {text!r}")
    if len(parts) == 3:
        return _Partial(parts, Version(*parts))
    return _Partial(parts)


def _next_bound(parts):
    """Exclusive upper bound ``<next-0`` for a one- or two-number partial."""
    if len(parts) == 1:
        return _below(parts[0] + 1, 0, 0)
    return _below(parts[0], parts[1] + 1, 0)


def _expand_comparator(op, partial):
    """Turn operator + partial version into a list of comparators."""
    if partial.full is not None:
        return [("=" if op == "" else op, partial.full)]
    parts = partial.parts
    if not parts:  # lone wildcard
        return [_NEVER] if op in (">", "<") else []
    low = Version(*partial.padded())
    if op in ("", "="):
        return [(">=", low), _next_bound(parts)]
    if op == ">=":
        return [(">=", low)]
    if op == "<":
        return [_below(*partial.padded())]
    if op == "<=":
        return [_next_bound(parts)]
    # op == ">": everything from the next boundary on
    if len(parts) == 1:
        return [(">=", Version(parts[0] + 1, 0, 0))]
    return [(">=", Version(parts[0], parts[1] + 1, 0))]


def _parse_comparator(token):
    op = next((o for o in _OPERATORS if token.startswith(o)), "")
    return op, _parse_partial(token[len(op):])


def _parse_caret_tilde(token):
    partial = _parse_partial(token[1:])
    if partial.full is None:
        raise ValueError(f"{token[0]} requires a full version: {token!r}")
    v = partial.full
    if token[0] == "~" or (v.major == 0 and v.minor > 0):
        upper = _below(v.major, v.minor + 1, 0)
    elif v.major > 0:
        upper = _below(v.major + 1, 0, 0)
    else:
        upper = _below(0, 0, v.patch + 1)
    return [(">=", v), upper], [v]


def _parse_hyphen(low_text, high_text):
    low, high = _parse_partial(low_text), _parse_partial(high_text)
    comparators = []
    if low.parts:
        comparators.append((">=", low.full or Version(*low.padded())))
    if high.full is not None:
        comparators.append(("<=", high.full))
    elif high.parts:
        comparators.append(_next_bound(high.parts))
    return comparators, [p.full for p in (low, high) if p.full is not None]


class _ComparatorSet:
    """AND of comparators, plus the versions that unlock prerelease matching."""

    def __init__(self, comparators, written):
        self.comparators = comparators
        self.prerelease_triples = {
            (v.major, v.minor, v.patch) for v in written if v.prerelease
        }

    @classmethod
    def parse(cls, text):
        tokens = text.split()
        if "-" in tokens:
            if len(tokens) != 3 or tokens[1] != "-":
                raise ValueError(f"invalid hyphen range: {text!r}")
            return cls(*_parse_hyphen(tokens[0], tokens[2]))
        comparators, written = [], []
        for token in tokens:
            if token[0] in "^~":
                found, versions = _parse_caret_tilde(token)
            else:
                op, partial = _parse_comparator(token)
                found = _expand_comparator(op, partial)
                versions = [partial.full] if partial.full is not None else []
            comparators.extend(found)
            written.extend(versions)
        return cls(comparators, written)

    def matches(self, version):
        for op, bound in self.comparators:
            if op == "never":
                return False
            if op == "=" and not version == bound:
                return False
            if op == "<" and not version < bound:
                return False
            if op == "<=" and not version <= bound:
                return False
            if op == ">" and not version > bound:
                return False
            if op == ">=" and not version >= bound:
                return False
        if version.prerelease:
            triple = (version.major, version.minor, version.patch)
            return triple in self.prerelease_triples
        return True


def _parse_range(text):
    if not isinstance(text, str):
        raise ValueError(f"range must be a string, got {type(text).__name__}")
    return [_ComparatorSet.parse(part) for part in text.split("||")]


def satisfies(version, range):
    """True if ``version`` (Version or str) satisfies the range string."""
    sets = _parse_range(range)
    if not isinstance(version, Version):
        version = Version.parse(version)
    return any(s.matches(version) for s in sets)


def max_satisfying(versions, range):
    """The highest valid version string satisfying ``range``, else ``None``."""
    sets = _parse_range(range)
    best, best_version = None, None
    for text in versions:
        try:
            version = Version.parse(text)
        except ValueError:
            continue
        if not any(s.matches(version) for s in sets):
            continue
        if best_version is None or version > best_version:
            best, best_version = text, version
    return best


def sort_versions(versions):
    """Sort version strings ascending by precedence (stable)."""
    return sorted(versions, key=Version.parse)
