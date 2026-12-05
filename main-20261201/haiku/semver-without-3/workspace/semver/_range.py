"""Version ranges: parsing comparator sets and matching versions against them."""

import functools
import operator
import re
from typing import NamedTuple, Optional

from ._version import Version

__all__ = ["satisfies", "max_satisfying"]

_NUMBER_RE = re.compile(r"0|[1-9][0-9]*")
_WILDCARDS = frozenset({"x", "X", "*"})
_COMPARATOR_RE = re.compile(r"(<=|>=|<|>|=|\^|~)?(.*)", re.DOTALL)
_OPERATORS = {
    "=": operator.eq,
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
}


class _Comparator(NamedTuple):
    """One simple test such as `>=1.2.3`.

    `user` is False for bounds generated from partial versions, carets, tildes
    and hyphen ranges (the `-0` bounds). Only user comparators can admit a
    prerelease version.
    """

    op: str
    version: Optional[Version]
    user: bool

    def matches(self, version):
        if self.op == "never":
            return False
        return _OPERATORS[self.op](version, self.version)


_NEVER = _Comparator("never", None, False)


def _full(text):
    """Return `text` as a full Version, or None if it is not one."""
    try:
        return Version.parse(text)
    except ValueError:
        return None


def _partial(text):
    """Return the leading numbers of a partial version such as `1`, `1.2` or `1.x`.

    The list is empty for a bare wildcard. Raises ValueError on anything else,
    including a number after a wildcard and prerelease or build metadata.
    """
    parts = text.split(".")
    if len(parts) > 3:
        raise ValueError(f"invalid version: {text!r}")
    numbers = []
    seen_wildcard = False
    for part in parts:
        if part in _WILDCARDS:
            seen_wildcard = True
        elif seen_wildcard or _NUMBER_RE.fullmatch(part) is None:
            raise ValueError(f"invalid version: {text!r}")
        else:
            numbers.append(int(part))
    return numbers


def _release(numbers, prerelease=()):
    """Build a version from leading numbers, padding missing parts with zeros."""
    padded = list(numbers) + [0] * (3 - len(numbers))
    return Version(*padded, prerelease=prerelease)


def _bump(numbers):
    """Increment the last given number: `1` -> `2`, `1.2` -> `1.3`."""
    bumped = list(numbers)
    bumped[-1] += 1
    return bumped


def _require_full(text, op):
    version = _full(text)
    if version is None:
        raise ValueError(f"{op!r} needs a full version, got {text!r}")
    return version


def _plain(op, text):
    """Comparators for `op` followed by a full or partial version."""
    version = _full(text)
    if version is not None:
        return (_Comparator(op, version, True),)

    numbers = _partial(text)
    if not numbers:  # a bare wildcard
        return (_NEVER,) if op in ("<", ">") else ()

    if op == "=":
        return (_Comparator(">=", _release(numbers), False),
                _Comparator("<", _release(_bump(numbers), (0,)), False))
    if op == ">":
        return (_Comparator(">=", _release(_bump(numbers)), False),)
    if op == ">=":
        return (_Comparator(">=", _release(numbers), False),)
    if op == "<":
        return (_Comparator("<", _release(numbers, (0,)), False),)
    # op == "<="
    return (_Comparator("<", _release(_bump(numbers), (0,)), False),)


def _caret(text):
    version = _require_full(text, "^")
    if version.major > 0:
        upper = (version.major + 1, 0, 0)
    elif version.minor > 0:
        upper = (0, version.minor + 1, 0)
    else:
        upper = (0, 0, version.patch + 1)
    return (_Comparator(">=", version, True),
            _Comparator("<", Version(*upper, prerelease=(0,)), False))


def _tilde(text):
    version = _require_full(text, "~")
    upper = (version.major, version.minor + 1, 0)
    return (_Comparator(">=", version, True),
            _Comparator("<", Version(*upper, prerelease=(0,)), False))


def _hyphen(low, high):
    comparators = []
    version = _full(low)
    if version is not None:
        comparators.append(_Comparator(">=", version, True))
    else:
        numbers = _partial(low)
        if numbers:
            comparators.append(_Comparator(">=", _release(numbers), False))

    version = _full(high)
    if version is not None:
        comparators.append(_Comparator("<=", version, True))
    else:
        numbers = _partial(high)
        if numbers:
            comparators.append(_Comparator("<", _release(_bump(numbers), (0,)), False))
    return tuple(comparators)


def _parse_comparator(token):
    match = _COMPARATOR_RE.fullmatch(token)
    op, text = match.group(1) or "", match.group(2)
    if op == "^":
        return _caret(text)
    if op == "~":
        return _tilde(text)
    return _plain(op or "=", text)


def _parse_set(text):
    """Parse one comparator set (AND of comparators). An empty set matches anything."""
    tokens = text.split()
    if "-" in tokens:
        if len(tokens) != 3 or tokens[1] != "-":
            raise ValueError(f"invalid hyphen range: {text!r}")
        return _hyphen(tokens[0], tokens[2])
    comparators = ()
    for token in tokens:
        comparators += _parse_comparator(token)
    return comparators


@functools.lru_cache(maxsize=256)
def _compile(text):
    return tuple(_parse_set(part) for part in text.split("||"))


def _parse_range(text):
    if not isinstance(text, str):
        raise ValueError(f"range must be a string, not {type(text).__name__}")
    return _compile(text)


def _set_matches(comparators, version):
    if not all(c.matches(version) for c in comparators):
        return False
    if not version.prerelease:
        return True
    # A prerelease only satisfies a set if the user wrote a prerelease
    # comparator on the same major.minor.patch.
    return any(c.user and c.version.prerelease and c.version.core == version.core
               for c in comparators)


def _any_set_matches(sets, version):
    return any(_set_matches(comparators, version) for comparators in sets)


def satisfies(version, range_):
    """Return True if `version` (a Version or string) is inside `range_`.

    Raises ValueError for an invalid version string or an invalid range.
    """
    if not isinstance(version, Version):
        version = Version.parse(version)
    return _any_set_matches(_parse_range(range_), version)


def max_satisfying(versions, range_):
    """Return the highest of `versions` that satisfies `range_`, as given, or None.

    Strings that are not valid versions are skipped. If several strings share
    the highest precedence, the first one in `versions` is returned.
    """
    sets = _parse_range(range_)
    best_text = None
    best_version = None
    for text in versions:
        try:
            version = Version.parse(text)
        except ValueError:
            continue
        if best_version is not None and not version > best_version:
            continue
        if _any_set_matches(sets, version):
            best_text, best_version = text, version
    return best_text
