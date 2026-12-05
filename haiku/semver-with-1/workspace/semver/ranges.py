"""Version ranges: comparator sets joined by ``||``, each set a whitespace AND.

A parsed range is a tuple of sets. A set holds *bounds* (``(op, Version)``
pairs that must all hold) and *anchors*, the prerelease versions the user
wrote in that set. A version with a prerelease satisfies a set only when some
anchor has the same MAJOR.MINOR.PATCH.
"""

import functools
import re

from .version import Version

__all__ = ["satisfies", "max_satisfying"]

_WILDCARDS = frozenset({"*", "x", "X"})
_NUMBER_RE = re.compile(r"0|[1-9][0-9]*")
_OPERATORS = ("<=", ">=", "<", ">", "=")  # longest first
_NEVER = "never"


class _Set:
    __slots__ = ("bounds", "anchors")

    def __init__(self, bounds, anchors):
        self.bounds = bounds
        self.anchors = anchors


def _pre_zero(major, minor, patch):
    """The generated ``-0`` bound: sorts just below the release."""
    return Version(major, minor, patch, prerelease=(0,))


def _parse_target(text, *, full_only=False):
    """Parse a version or partial version.

    Returns ``("full", Version)`` or ``("partial", (major, minor, patch))``
    where each partial component is an int or ``None`` for a wildcard.
    """
    try:
        version = Version.parse(text)
    except ValueError:
        version = None
    if version is not None:
        return ("full", version)
    if full_only:
        raise ValueError(f"a full version is required here: {text!r}")

    parts = text.split(".")
    if len(parts) > 3:
        raise ValueError(f"invalid version: {text!r}")
    values = []
    for part in parts:
        if part in _WILDCARDS:
            values.append(None)
        elif _NUMBER_RE.fullmatch(part):
            values.append(int(part))
        else:
            raise ValueError(f"invalid version: {text!r}")
    values += [None] * (3 - len(values))
    # A number may not follow a wildcard: "1.x.3" is invalid.
    seen_wildcard = False
    for value in values:
        if value is None:
            seen_wildcard = True
        elif seen_wildcard:
            raise ValueError(f"a number cannot follow a wildcard: {text!r}")
    return ("partial", tuple(values))


def _partial_bounds(op, major, minor, specified):
    """Bounds for a partial version with ``specified`` (1 or 2) leading numbers."""
    if specified == 1:
        low = Version(major, 0, 0)
        high = Version(major + 1, 0, 0)
    else:
        low = Version(major, minor, 0)
        high = Version(major, minor + 1, 0)
    if op in (None, "="):
        return [(">=", low), ("<", _pre_zero(high.major, high.minor, high.patch))]
    if op == ">=":
        return [(">=", low)]
    if op == ">":
        return [(">=", high)]
    if op == "<":
        return [("<", _pre_zero(low.major, low.minor, low.patch))]
    if op == "<=":
        return [("<", _pre_zero(high.major, high.minor, high.patch))]
    raise ValueError(f"unknown operator: {op!r}")


def _comparator(token):
    """Compile one comparator token into ``(bounds, anchors)``."""
    if token[0] in "^~":
        return _caret_or_tilde(token[0], token[1:])

    op = None
    target = token
    for candidate in _OPERATORS:
        if token.startswith(candidate):
            op, target = candidate, token[len(candidate):]
            break

    kind, value = _parse_target(target)
    if kind == "full":
        anchors = [value] if value.prerelease else []
        return [(op or "=", value)], anchors

    major, minor, patch = value
    if major is None:  # "*", "x", "X" (or "*.*.*")
        if op in ("<", ">"):
            return [(_NEVER, None)], []
        return [], []
    specified = 1 if minor is None else 2
    return _partial_bounds(op, major, minor or 0, specified), []


def _caret_or_tilde(symbol, target):
    _, version = _parse_target(target, full_only=True)
    if symbol == "^":
        if version.major > 0:
            upper = _pre_zero(version.major + 1, 0, 0)
        elif version.minor > 0:
            upper = _pre_zero(0, version.minor + 1, 0)
        else:
            upper = _pre_zero(0, 0, version.patch + 1)
    else:  # "~"
        upper = _pre_zero(version.major, version.minor + 1, 0)
    anchors = [version] if version.prerelease else []
    return [(">=", version), ("<", upper)], anchors


def _hyphen(left, right):
    """Compile ``A - B`` into ``(bounds, anchors)``."""
    bounds = []
    anchors = []

    kind, value = _parse_target(left)
    if kind == "full":
        bounds.append((">=", value))
        if value.prerelease:
            anchors.append(value)
    elif value[0] is not None:
        bounds.append((">=", Version(value[0], value[1] or 0, 0)))

    kind, value = _parse_target(right)
    if kind == "full":
        bounds.append(("<=", value))
        if value.prerelease:
            anchors.append(value)
    elif value[0] is not None:
        major, minor = value[0], value[1]
        if minor is None:
            bounds.append(("<", _pre_zero(major + 1, 0, 0)))
        else:
            bounds.append(("<", _pre_zero(major, minor + 1, 0)))
    return bounds, anchors


def _compile_set(tokens):
    if not tokens:
        return _Set([], [])
    if len(tokens) == 3 and tokens[1] == "-":
        return _Set(*_hyphen(tokens[0], tokens[2]))
    bounds = []
    anchors = []
    for token in tokens:
        if token == "-":
            raise ValueError("a hyphen range must be exactly 'A - B' on its own")
        comparator_bounds, comparator_anchors = _comparator(token)
        bounds.extend(comparator_bounds)
        anchors.extend(comparator_anchors)
    return _Set(bounds, anchors)


@functools.lru_cache(maxsize=256)
def _compile_text(text):
    return tuple(_compile_set(part.split()) for part in text.split("||"))


def _compile(range_):
    if not isinstance(range_, str):
        raise ValueError(f"range must be a string, not {type(range_).__name__}")
    return _compile_text(range_)


def _as_version(version):
    if isinstance(version, Version):
        return version
    return Version.parse(version)


def _holds(version, op, bound):
    if op == _NEVER:
        return False
    if op == "=":
        return version == bound
    if op == "<":
        return version < bound
    if op == "<=":
        return version <= bound
    if op == ">":
        return version > bound
    return version >= bound  # ">="


def _set_matches(compiled, version):
    if version.prerelease:
        triple = (version.major, version.minor, version.patch)
        if not any(
            anchor.prerelease and (anchor.major, anchor.minor, anchor.patch) == triple
            for anchor in compiled.anchors
        ):
            return False
    return all(_holds(version, op, bound) for op, bound in compiled.bounds)


def satisfies(version, range_):
    """Return True if ``version`` (a Version or string) satisfies ``range_``.

    Raises ValueError for an invalid version string or an invalid range.
    """
    parsed = _as_version(version)
    return any(_set_matches(compiled, parsed) for compiled in _compile(range_))


def max_satisfying(versions, range_):
    """Return the highest of ``versions`` satisfying ``range_``, as given, or None.

    Strings that are not valid versions are skipped. Raises ValueError for an
    invalid range. Among equal-precedence matches the first one wins.
    """
    compiled = _compile(range_)
    best_text = None
    best_version = None
    for text in versions:
        try:
            candidate = Version.parse(text)
        except ValueError:
            continue
        if not any(_set_matches(s, candidate) for s in compiled):
            continue
        if best_version is None or candidate > best_version:
            best_text, best_version = text, candidate
    return best_text
