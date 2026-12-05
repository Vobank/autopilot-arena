"""Version ranges: comparator sets joined by `||`, matched against versions."""

import operator
import re

from .version import Version

_NUMBER_RE = re.compile(r"0|[1-9][0-9]*")
_WILDCARDS = frozenset(("x", "X", "*"))
# Two-character operators must come before their one-character prefixes.
_OPERATORS = ("<=", ">=", "^", "~", "<", ">", "=")
_COMPARE = {
    "": operator.eq,
    "=": operator.eq,
    ">": operator.gt,
    ">=": operator.ge,
    "<": operator.lt,
    "<=": operator.le,
}
_ZERO_PRERELEASE = (0,)
# No version sorts below 0.0.0-0, so `< _BELOW_ALL` matches nothing.
_BELOW_ALL = Version(0, 0, 0, _ZERO_PRERELEASE)


def _split_operator(token):
    for operator_text in _OPERATORS:
        if token.startswith(operator_text):
            return operator_text, token[len(operator_text):]
    return "", token


def _parse_partial(text):
    """Parse a full or partial version.

    Returns a Version for a full version. Otherwise returns a (major, minor, patch)
    tuple in which None marks a wildcard or an omitted component.
    """
    if "-" in text or "+" in text:
        # Only full versions may carry a prerelease or build.
        return Version.parse(text)
    parts = text.split(".")
    if len(parts) > 3:
        raise ValueError(f"invalid version: {text!r}")
    numbers = []
    wildcard_seen = False
    for part in parts:
        if part in _WILDCARDS:
            wildcard_seen = True
            numbers.append(None)
        elif _NUMBER_RE.fullmatch(part) and not wildcard_seen:
            numbers.append(int(part))
        else:
            raise ValueError(f"invalid version: {text!r}")
    numbers.extend([None] * (3 - len(numbers)))
    if None not in numbers:
        return Version(*numbers)
    return tuple(numbers)


def _require_full(text, operator_text):
    parsed = _parse_partial(text)
    if not isinstance(parsed, Version):
        raise ValueError(f"{operator_text!r} needs a full version, got {text!r}")
    return parsed


def _anchors(version):
    """User-written versions that can admit prereleases of their MAJOR.MINOR.PATCH."""
    return (version,) if version.prerelease else ()


def _with_zero_prerelease(version):
    return Version(version.major, version.minor, version.patch, _ZERO_PRERELEASE)


def _comparator(operator_text, text):
    """Expand one comparator into (constraints, anchors).

    constraints is a list of (compare_function, Version) pairs that must all hold.
    anchors lists the user-written prerelease versions in the comparator.
    """
    if operator_text == "^":
        low = _require_full(text, operator_text)
        if low.major:
            high = Version(low.major + 1, 0, 0, _ZERO_PRERELEASE)
        elif low.minor:
            high = Version(0, low.minor + 1, 0, _ZERO_PRERELEASE)
        else:
            high = Version(0, 0, low.patch + 1, _ZERO_PRERELEASE)
        return [(operator.ge, low), (operator.lt, high)], _anchors(low)

    if operator_text == "~":
        low = _require_full(text, operator_text)
        high = Version(low.major, low.minor + 1, 0, _ZERO_PRERELEASE)
        return [(operator.ge, low), (operator.lt, high)], _anchors(low)

    parsed = _parse_partial(text)
    if isinstance(parsed, Version):
        return [(_COMPARE[operator_text], parsed)], _anchors(parsed)

    known = [part for part in parsed if part is not None]  # wildcards are trailing
    if not known:
        # `*`, `x`, `X`: any version, except that `<*` and `>*` match nothing.
        if operator_text in ("<", ">"):
            return [(operator.lt, _BELOW_ALL)], []
        return [], []

    count = len(known)
    floor = Version(*known, *([0] * (3 - count)))
    next_floor = Version(*known[:-1], known[-1] + 1, *([0] * (3 - count)))
    if operator_text in ("", "="):
        return [(operator.ge, floor), (operator.lt, _with_zero_prerelease(next_floor))], []
    if operator_text == ">=":
        return [(operator.ge, floor)], []
    if operator_text == ">":
        return [(operator.ge, next_floor)], []
    if operator_text == "<":
        return [(operator.lt, _with_zero_prerelease(floor))], []
    if operator_text == "<=":
        return [(operator.lt, _with_zero_prerelease(next_floor))], []
    raise ValueError(f"unknown operator {operator_text!r}")


class _ComparatorSet:
    """Comparators joined by whitespace: all must hold."""

    __slots__ = ("constraints", "anchors")

    def __init__(self, constraints, anchors):
        self.constraints = constraints
        self.anchors = anchors

    def matches(self, version):
        if version.prerelease and not any(
            (anchor.major, anchor.minor, anchor.patch)
            == (version.major, version.minor, version.patch)
            for anchor in self.anchors
        ):
            return False
        return all(compare(version, bound) for compare, bound in self.constraints)


def _parse_set(text):
    tokens = text.split()
    if not tokens:
        return _ComparatorSet([], [])
    if "-" in tokens:
        # Hyphen range: `A - B` means `>=A <=B`, and it must be the whole set.
        if len(tokens) != 3 or tokens[1] != "-":
            raise ValueError(f"invalid hyphen range: {text!r}")
        tokens = [">=" + tokens[0], "<=" + tokens[2]]
    constraints = []
    anchors = []
    for token in tokens:
        comparator_constraints, comparator_anchors = _comparator(*_split_operator(token))
        constraints.extend(comparator_constraints)
        anchors.extend(comparator_anchors)
    return _ComparatorSet(constraints, anchors)


def _parse_range(text):
    if not isinstance(text, str):
        raise ValueError(f"expected a range string, not {type(text).__name__}")
    return [_parse_set(part) for part in text.split("||")]


def _matches_any(sets, version):
    return any(comparator_set.matches(version) for comparator_set in sets)


def satisfies(version, range):
    """Return True if `version` (a Version or string) is within `range`.

    Raise ValueError if either argument is invalid.
    """
    if not isinstance(version, Version):
        version = Version.parse(version)
    return _matches_any(_parse_range(range), version)


def max_satisfying(versions, range):
    """Return the highest of `versions` (strings) matching `range`, as given.

    Strings that are not valid versions are skipped. Among equal-precedence
    candidates the first one wins. Return None if nothing matches.
    """
    sets = _parse_range(range)
    best_version = None
    best_text = None
    for text in versions:
        try:
            candidate = Version.parse(text)
        except ValueError:
            continue
        if _matches_any(sets, candidate) and (best_version is None or candidate > best_version):
            best_version = candidate
            best_text = text
    return best_text
