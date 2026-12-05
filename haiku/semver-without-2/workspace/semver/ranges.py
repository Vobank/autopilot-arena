"""Range expressions: parsing and matching.

A range is comparator sets joined by ``||``; a set is comparators joined by whitespace
(or a single hyphen range ``A - B``). Each set is compiled into a ``_Clause``.
"""

from __future__ import annotations

import operator
import re
from dataclasses import dataclass
from functools import lru_cache

from .version import VERSION_RE, Version

_OPERATORS = ("<=", ">=", "<", ">", "=")
_OPERATOR_FUNCS = {
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
    "=": operator.eq,
}
_WILDCARDS = frozenset("xX*")
_PART_RE = re.compile(r"0|[1-9][0-9]*|[xX*]")


@dataclass(frozen=True)
class _Clause:
    """One comparator set.

    ``bounds`` must all hold. ``anchors`` are the prerelease versions the user wrote in the set:
    a version with a prerelease only matches if one anchor shares its MAJOR.MINOR.PATCH.
    ``never`` marks a set that matches nothing (e.g. ``<*``).
    """

    bounds: tuple[tuple[str, Version], ...] = ()
    anchors: tuple[Version, ...] = ()
    never: bool = False

    def __and__(self, other: _Clause) -> _Clause:
        return _Clause(
            self.bounds + other.bounds,
            self.anchors + other.anchors,
            self.never or other.never,
        )

    def matches(self, version: Version) -> bool:
        if self.never:
            return False
        if not all(_OPERATOR_FUNCS[op](version, bound) for op, bound in self.bounds):
            return False
        if not version.prerelease:
            return True
        return any(
            (a.major, a.minor, a.patch) == (version.major, version.minor, version.patch)
            for a in self.anchors
        )


def _anchors(version: Version) -> tuple[Version, ...]:
    return (version,) if version.prerelease else ()


def _full(op: str, version: Version) -> _Clause:
    return _Clause(((op or "=", version),), _anchors(version))


def _partial(op: str, numbers: list[int]) -> _Clause:
    """Expand a partial version (1 or 2 leading numbers) per the partial-version rules."""
    if not numbers:  # only wildcards: "*", "x.x", ...
        return _Clause(never=op in (">", "<"))
    major, minor = numbers[0], numbers[1] if len(numbers) > 1 else 0
    lower = Version(major, minor, 0) if len(numbers) == 2 else Version(major, 0, 0)
    # The first version past the wildcard position, e.g. 1.3.0 for "1.2" and 2.0.0 for "1".
    next_up = Version(major, minor + 1, 0) if len(numbers) == 2 else Version(major + 1, 0, 0)
    # "-0" is the lowest possible prerelease, so the bound excludes every prerelease of that version.
    lower_pre = Version(lower.major, lower.minor, lower.patch, (0,))
    next_pre = Version(next_up.major, next_up.minor, next_up.patch, (0,))
    if op in ("", "="):
        bounds = ((">=", lower), ("<", next_pre))
    elif op == ">=":
        bounds = ((">=", lower),)
    elif op == ">":
        bounds = ((">=", next_up),)
    elif op == "<":
        bounds = (("<", lower_pre),)
    else:  # "<="
        bounds = (("<", next_pre),)
    return _Clause(bounds)


def _partial_numbers(text: str) -> list[int]:
    """Return the leading numeric parts of a partial version; wildcards must trail."""
    parts = text.split(".")
    if len(parts) > 3:
        raise ValueError(f"invalid version in range: {text!r}")
    numbers: list[int] = []
    wildcard_seen = False
    for part in parts:
        if _PART_RE.fullmatch(part) is None:
            raise ValueError(f"invalid version in range: {text!r}")
        if part in _WILDCARDS:
            wildcard_seen = True
        elif wildcard_seen:
            raise ValueError(f"a number cannot follow a wildcard: {text!r}")
        else:
            numbers.append(int(part))
    return numbers


def _operand(op: str, text: str) -> _Clause:
    """A version (full, partial or wildcard) with an optional operator."""
    if text in _WILDCARDS:
        return _partial(op, [])
    if VERSION_RE.fullmatch(text):
        return _full(op, Version.parse(text))
    return _partial(op, _partial_numbers(text))


def _caret(version: Version) -> _Clause:
    if version.major > 0:
        upper = Version(version.major + 1, 0, 0, (0,))
    elif version.minor > 0:
        upper = Version(0, version.minor + 1, 0, (0,))
    else:
        upper = Version(0, 0, version.patch + 1, (0,))
    return _Clause(((">=", version), ("<", upper)), _anchors(version))


def _tilde(version: Version) -> _Clause:
    upper = Version(version.major, version.minor + 1, 0, (0,))
    return _Clause(((">=", version), ("<", upper)), _anchors(version))


def _full_only(text: str, token: str) -> Version:
    if VERSION_RE.fullmatch(text) is None:
        raise ValueError(f"{token!r} requires a full version")
    return Version.parse(text)


def _comparator(token: str) -> _Clause:
    if token[0] == "^":
        return _caret(_full_only(token[1:], token))
    if token[0] == "~":
        return _tilde(_full_only(token[1:], token))
    op = next((o for o in _OPERATORS if token.startswith(o)), "")
    return _operand(op, token[len(op) :])


def _comparator_set(text: str) -> _Clause:
    tokens = text.split()
    if not tokens:  # an empty set means any version
        return _Clause()
    if "-" in tokens:
        if len(tokens) != 3 or tokens[1] != "-":
            raise ValueError(f"hyphen range must be exactly 'A - B': {text!r}")
        return _operand(">=", tokens[0]) & _operand("<=", tokens[2])
    clause = _Clause()
    for token in tokens:
        clause = clause & _comparator(token)
    return clause


@lru_cache(maxsize=256)
def parse_range(text: str) -> tuple[_Clause, ...]:
    """Compile a range expression into its OR-ed comparator sets; raise ValueError if invalid."""
    return tuple(_comparator_set(part) for part in text.split("||"))


def satisfies(version: Version | str, range_: str) -> bool:
    """Return whether ``version`` satisfies the range expression ``range_``."""
    if not isinstance(version, Version):
        version = Version.parse(version)
    return any(clause.matches(version) for clause in parse_range(range_))
