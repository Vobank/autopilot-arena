"""Version ranges: comparator sets joined by ``||``, with ``satisfies`` and ``max_satisfying``.

A range is parsed into a tuple of comparator sets. Each set is a list of *bounds*
(operator, Version) that must all hold, plus *anchors*: the prerelease versions the
user wrote in the set. A prerelease candidate is accepted only when some anchor has
the same MAJOR.MINOR.PATCH.
"""

from __future__ import annotations

import operator
import re
from functools import lru_cache
from typing import Iterable, NamedTuple, Optional, Tuple, Union

from .version import Version

# A bound that no version satisfies (produced by e.g. "<*" or ">x").
_NEVER = ("never", None)

_OPERATORS = {
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
    "=": operator.eq,
}

_WILDCARDS = frozenset(("x", "X", "*"))
_NUMBER_RE = re.compile(r"0|[1-9][0-9]*")
_COMPARATOR_RE = re.compile(r"(<=|>=|<|>|=)?(.*)", re.DOTALL)

Bound = Tuple[str, Optional[Version]]


class _ComparatorSet(NamedTuple):
    bounds: Tuple[Bound, ...]
    anchors: Tuple[Version, ...]


def _anchors(*versions: Version) -> list[Version]:
    return [v for v in versions if v.prerelease]


def _expand(op: str, text: str) -> tuple[list[Bound], list[Version]]:
    """Expand one comparator. ``op`` is '' when the user wrote no operator."""
    op = op or "="
    core = re.split(r"[-+]", text, maxsplit=1)[0]
    parts = core.split(".")

    if len(parts) == 3 and all(_NUMBER_RE.fullmatch(p) for p in parts):
        version = Version.parse(text)
        return [(op, version)], _anchors(version)

    if core != text:
        raise ValueError(f"prerelease and build require a full version: {text!r}")
    if len(parts) > 3:
        raise ValueError(f"too many version components: {text!r}")

    numbers: list[int] = []
    for part in parts:
        if not _NUMBER_RE.fullmatch(part):
            break
        numbers.append(int(part))
    if any(part not in _WILDCARDS for part in parts[len(numbers):]):
        raise ValueError(f"invalid version: {text!r}")

    if not numbers:  # a lone wildcard: any version, or nothing for strict operators
        return ([] if op in ("=", ">=", "<=") else [_NEVER]), []

    padded = numbers + [0] * (3 - len(numbers))
    lower = Version(*padded)
    if len(numbers) == 1:
        upper = Version(numbers[0] + 1, 0, 0)
    else:
        upper = Version(numbers[0], numbers[1] + 1, 0)
    lower_pre = Version(*padded, prerelease=(0,))
    upper_pre = Version(upper.major, upper.minor, upper.patch, prerelease=(0,))

    if op == "=":
        bounds = [(">=", lower), ("<", upper_pre)]
    elif op == ">=":
        bounds = [(">=", lower)]
    elif op == ">":
        bounds = [(">=", upper)]
    elif op == "<":
        bounds = [("<", lower_pre)]
    else:  # "<="
        bounds = [("<", upper_pre)]
    return bounds, []


def _full_version(text: str, kind: str) -> Version:
    try:
        return Version.parse(text)
    except ValueError:
        raise ValueError(f"{kind} requires a full version: {text!r}") from None


def _expand_token(token: str) -> tuple[list[Bound], list[Version]]:
    if token[0] in "^~":
        version = _full_version(token[1:], "caret" if token[0] == "^" else "tilde")
        if token[0] == "^":
            if version.major:
                upper = Version(version.major + 1, 0, 0, prerelease=(0,))
            elif version.minor:
                upper = Version(0, version.minor + 1, 0, prerelease=(0,))
            else:
                upper = Version(0, 0, version.patch + 1, prerelease=(0,))
        else:
            upper = Version(version.major, version.minor + 1, 0, prerelease=(0,))
        return [(">=", version), ("<", upper)], _anchors(version)

    match = _COMPARATOR_RE.fullmatch(token)
    return _expand(match.group(1) or "", match.group(2))


def _parse_set(text: str) -> _ComparatorSet:
    tokens = text.split()
    bounds: list[Bound] = []
    anchors: list[Version] = []

    if "-" in tokens:  # hyphen range: "A - B" must be the whole set
        if len(tokens) != 3 or tokens[1] != "-":
            raise ValueError(f"invalid hyphen range: {text.strip()!r}")
        for op, token in ((">=", tokens[0]), ("<=", tokens[2])):
            found_bounds, found_anchors = _expand(op, token)
            bounds += found_bounds
            anchors += found_anchors
    else:
        for token in tokens:
            found_bounds, found_anchors = _expand_token(token)
            bounds += found_bounds
            anchors += found_anchors

    return _ComparatorSet(tuple(bounds), tuple(anchors))


@lru_cache(maxsize=512)
def _parse_range(text: str) -> tuple[_ComparatorSet, ...]:
    return tuple(_parse_set(part) for part in text.split("||"))


def _bound_holds(bound: Bound, version: Version) -> bool:
    op, target = bound
    return op != "never" and _OPERATORS[op](version, target)


def _set_matches(comparator_set: _ComparatorSet, version: Version) -> bool:
    if not all(_bound_holds(bound, version) for bound in comparator_set.bounds):
        return False
    if not version.prerelease:
        return True
    base = (version.major, version.minor, version.patch)
    return any((a.major, a.minor, a.patch) == base for a in comparator_set.anchors)


def satisfies(version: Union[Version, str], range_: str) -> bool:
    """Return True if ``version`` satisfies the semver range ``range_``.

    Raises ValueError for an invalid version string or an invalid range.
    """
    sets = _parse_range(range_)
    if not isinstance(version, Version):
        version = Version.parse(version)
    return any(_set_matches(s, version) for s in sets)


def max_satisfying(versions: Iterable[str], range_: str) -> Optional[str]:
    """Return the highest of ``versions`` satisfying ``range_``, as given, or None.

    Strings that are not valid versions are skipped. Raises ValueError for an invalid range.
    """
    sets = _parse_range(range_)
    best: Optional[Version] = None
    best_text: Optional[str] = None
    for text in versions:
        try:
            candidate = Version.parse(text)
        except ValueError:
            continue
        if best is not None and candidate <= best:
            continue
        if any(_set_matches(s, candidate) for s in sets):
            best, best_text = candidate, text
    return best_text
