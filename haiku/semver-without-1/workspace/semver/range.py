"""Version ranges: ``satisfies``, ``max_satisfying``.

A range is comparator sets joined by ``||``; a set is comparators joined by
whitespace (AND). Each comparator expands to primitive bounds such as
``>=1.2.0`` and ``<1.3.0-0``. Ranges are parsed into these bounds once, then
matched against versions.
"""

from __future__ import annotations

import operator
from typing import Callable, Iterable, NamedTuple

from .version import NUMERIC_RE, Version, parse_build, parse_prerelease

_WILDCARDS = frozenset({"x", "X", "*"})
# Two-character operators must come before their one-character prefixes.
_OPERATORS = ("^", "~", "<=", ">=", "<", ">", "=")
_COMPARE: dict[str, Callable[[Version, Version], bool]] = {
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
    "=": operator.eq,
}
# A bound no version satisfies, used for "<*" and ">*" (no version is below 0.0.0).
_NOTHING = (("<", Version(0, 0, 0)),)


class _Spec(NamedTuple):
    """A version as written in a range: each number may be None (a wildcard)."""

    major: int | None
    minor: int | None
    patch: int | None
    prerelease: tuple = ()
    build: tuple = ()

    @property
    def is_any(self) -> bool:
        return self.major is None

    @property
    def is_full(self) -> bool:
        return None not in (self.major, self.minor, self.patch)


class _ComparatorSet:
    """One AND-group of bounds, plus the user-written prereleases that allow matching prereleases."""

    __slots__ = ("bounds", "anchors")

    def __init__(self, bounds: list, anchors: list) -> None:
        self.bounds = bounds  # list of (operator string, Version)
        self.anchors = anchors  # user-written Versions that carry a prerelease

    def matches(self, version: Version) -> bool:
        if version.prerelease:
            core = (version.major, version.minor, version.patch)
            if not any((a.major, a.minor, a.patch) == core for a in self.anchors):
                return False
        return all(_COMPARE[op](version, bound) for op, bound in self.bounds)


def _parse_spec(text: str) -> _Spec:
    core, plus, build_text = text.partition("+")
    build = parse_build(build_text) if plus else ()
    core, dash, prerelease_text = core.partition("-")
    prerelease = parse_prerelease(prerelease_text) if dash else ()

    parts = core.split(".")
    if len(parts) > 3:
        raise ValueError(f"invalid version in range: {text!r}")
    numbers: list[int | None] = []
    seen_wildcard = False
    for part in parts:
        if part in _WILDCARDS:
            seen_wildcard = True
            numbers.append(None)
        elif seen_wildcard or not NUMERIC_RE.fullmatch(part):
            # A number may not follow a wildcard, e.g. "1.x.3".
            raise ValueError(f"invalid version in range: {text!r}")
        else:
            numbers.append(int(part))
    numbers.extend([None] * (3 - len(numbers)))

    spec = _Spec(numbers[0], numbers[1], numbers[2], prerelease, build)
    if not spec.is_full and (prerelease or build):
        raise ValueError(f"prerelease or build requires a full version: {text!r}")
    return spec


def _anchors(version: Version) -> list:
    return [version] if version.prerelease else []


def _expand(op: str | None, spec: _Spec) -> tuple[list, list]:
    """Expand one comparator into (bounds, anchors)."""
    if op in ("^", "~") and not spec.is_full:
        raise ValueError(f"'{op}' requires a full version")

    if spec.is_any:
        if op in (None, "=", ">=", "<="):
            return [], []
        return list(_NOTHING), []  # "<*" and ">*"

    major, minor, patch = spec.major, spec.minor, spec.patch

    if op in ("^", "~"):
        lower = Version(major, minor, patch, spec.prerelease, spec.build)
        if op == "~":
            upper = Version(major, minor + 1, 0, (0,))
        elif major > 0:
            upper = Version(major + 1, 0, 0, (0,))
        elif minor > 0:
            upper = Version(0, minor + 1, 0, (0,))
        else:
            upper = Version(0, 0, patch + 1, (0,))
        return [(">=", lower), ("<", upper)], _anchors(lower)

    if spec.is_full:
        version = Version(major, minor, patch, spec.prerelease, spec.build)
        return [(op or "=", version)], _anchors(version)

    # Partial version: minor and/or patch are wildcards.
    if op in (None, "="):
        if minor is None:
            return [(">=", Version(major, 0, 0)), ("<", Version(major + 1, 0, 0, (0,)))], []
        return [(">=", Version(major, minor, 0)), ("<", Version(major, minor + 1, 0, (0,)))], []
    if op == ">=":
        return [(">=", Version(major, minor or 0, 0))], []
    if op == ">":
        if minor is None:
            return [(">=", Version(major + 1, 0, 0))], []
        return [(">=", Version(major, minor + 1, 0))], []
    if op == "<":
        return [("<", Version(major, minor or 0, 0, (0,)))], []
    if op == "<=":
        if minor is None:
            return [("<", Version(major + 1, 0, 0, (0,)))], []
        return [("<", Version(major, minor + 1, 0, (0,)))], []
    raise ValueError(f"'{op}' cannot be used with a partial version")


def _split_operator(token: str) -> tuple[str | None, str]:
    for op in _OPERATORS:
        if token.startswith(op):
            return op, token[len(op):]
    return None, token


def _parse_set(text: str) -> _ComparatorSet:
    tokens = text.split()
    if not tokens:
        return _ComparatorSet([], [])  # an empty set means any version

    if "-" in tokens:
        # Hyphen range: "A - B" must be the whole set.
        if len(tokens) != 3 or tokens[1] != "-":
            raise ValueError(f"invalid hyphen range: {text!r}")
        lower_bounds, lower_anchors = _expand(">=", _parse_spec(tokens[0]))
        upper_bounds, upper_anchors = _expand("<=", _parse_spec(tokens[2]))
        return _ComparatorSet(lower_bounds + upper_bounds, lower_anchors + upper_anchors)

    bounds: list = []
    anchors: list = []
    for token in tokens:
        op, rest = _split_operator(token)
        comparator_bounds, comparator_anchors = _expand(op, _parse_spec(rest))
        bounds.extend(comparator_bounds)
        anchors.extend(comparator_anchors)
    return _ComparatorSet(bounds, anchors)


def _parse_range(text: str) -> list[_ComparatorSet]:
    if not isinstance(text, str):
        raise ValueError(f"range must be a string, not {type(text).__name__}")
    return [_parse_set(part) for part in text.split("||")]


def _coerce_version(version: object) -> Version:
    if isinstance(version, Version):
        return version
    return Version.parse(version)  # raises ValueError for non-strings and bad text


def satisfies(version: Version | str, range: str) -> bool:
    """Return True if ``version`` is in ``range``. Raises ValueError on invalid input."""
    candidate = _coerce_version(version)
    return any(comparator_set.matches(candidate) for comparator_set in _parse_range(range))


def max_satisfying(versions: Iterable[str], range: str) -> str | None:
    """Return the highest of ``versions`` that satisfies ``range``, as given.

    Strings that are not valid versions are skipped. Among equal-precedence
    versions the first one wins. Returns None when nothing matches.
    """
    comparator_sets = _parse_range(range)
    best_text: str | None = None
    best: Version | None = None
    for text in versions:
        try:
            candidate = _coerce_version(text)
        except ValueError:
            continue
        if best is not None and candidate <= best:
            continue
        if any(s.matches(candidate) for s in comparator_sets):
            best_text, best = text, candidate
    return best_text
