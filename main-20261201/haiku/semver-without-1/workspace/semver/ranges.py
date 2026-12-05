"""Version ranges: ``||`` / whitespace / hyphen / caret / tilde / partial syntax."""

import operator
import re
from functools import lru_cache
from typing import NamedTuple

from semver.version import Version

_WILDCARDS = frozenset({"x", "X", "*"})
_NUMBER_RE = re.compile(r"0|[1-9][0-9]*")
_HYPHEN_RE = re.compile(r"(\S+)\s+-\s+(\S+)")

_COMPARE = {
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
    "=": operator.eq,
}


class _Comparator(NamedTuple):
    # op is one of _COMPARE's keys, "*" (matches everything) or "never".
    op: str
    version: Version | None
    # False for the generated "-0" upper bounds, which must not unlock prereleases.
    allow_pre: bool


_ANY = _Comparator("*", None, False)
_NEVER = _Comparator("never", None, False)


def _floor(version):
    """``version`` with a ``-0`` prerelease, the lowest prerelease of its core."""
    return Version(version.major, version.minor, version.patch, (0,))


def _parse_version_body(text):
    """Parse a possibly partial version without an operator.

    Returns ``(numbers, full)``: the leading numeric parts, and the Version
    when all three parts are numeric (``None`` for partial versions).
    """
    if "-" in text or "+" in text:
        # Prerelease and build are only allowed on full versions.
        full = Version.parse(text)
        return [full.major, full.minor, full.patch], full

    parts = text.split(".")
    if len(parts) > 3:
        raise ValueError(f"invalid version in range: {text!r}")
    numbers = []
    for part in parts:
        if part in _WILDCARDS:
            break
        if not _NUMBER_RE.fullmatch(part):
            raise ValueError(f"invalid version in range: {text!r}")
        numbers.append(int(part))
    if not numbers or any(part not in _WILDCARDS for part in parts[len(numbers):]):
        # Covers "x.1" (wildcard first) and "1.x.3" (number after wildcard).
        raise ValueError(f"invalid version in range: {text!r}")
    if len(numbers) == 3:
        return numbers, Version(*numbers)
    return numbers, None


def _comparators(op, text):
    """Expand one operator and version text into comparators."""
    if text in _WILDCARDS:
        if op in ("^", "~"):
            raise ValueError(f"{op} requires a full version, got {text!r}")
        if op in ("<", ">"):
            return (_NEVER,)
        return (_ANY,)

    numbers, full = _parse_version_body(text)

    if op in ("^", "~"):
        if full is None:
            raise ValueError(f"{op} requires a full version, got {text!r}")
        if op == "~":
            upper = Version(full.major, full.minor + 1, 0, (0,))
        elif full.major > 0:
            upper = Version(full.major + 1, 0, 0, (0,))
        elif full.minor > 0:
            upper = Version(0, full.minor + 1, 0, (0,))
        else:
            upper = Version(0, 0, full.patch + 1, (0,))
        return (_Comparator(">=", full, True), _Comparator("<", upper, False))

    if full is not None:
        return (_Comparator("=" if op in ("", "=") else op, full, True),)

    # Partial version: one or two numeric parts.
    lower = Version(numbers[0], numbers[1] if len(numbers) > 1 else 0, 0)
    if len(numbers) == 1:
        upper = Version(numbers[0] + 1, 0, 0)
    else:
        upper = Version(numbers[0], numbers[1] + 1, 0)

    if op in ("", "="):
        return (_Comparator(">=", lower, True), _Comparator("<", _floor(upper), False))
    if op == ">=":
        return (_Comparator(">=", lower, True),)
    if op == ">":
        return (_Comparator(">=", upper, True),)
    if op == "<":
        return (_Comparator("<", _floor(lower), False),)
    # op == "<="
    return (_Comparator("<", _floor(upper), False),)


def _parse_comparator(token):
    if token[:2] in ("<=", ">="):
        op = token[:2]
    elif token[:1] in ("<", ">", "=", "^", "~"):
        op = token[:1]
    else:
        op = ""
    return _comparators(op, token[len(op):])


def _parse_set(text):
    """Parse one AND-set (whitespace-separated comparators or a hyphen range)."""
    text = text.strip()
    if not text:
        return ()  # an empty set means any version
    hyphen = _HYPHEN_RE.fullmatch(text)
    if hyphen:
        low, high = hyphen.groups()
        return _comparators(">=", low) + _comparators("<=", high)
    comparators = []
    for token in text.split():
        comparators.extend(_parse_comparator(token))
    return tuple(comparators)


@lru_cache(maxsize=256)
def _parse_range(text):
    """Parse a full range into a tuple of comparator sets (OR of ANDs)."""
    if not isinstance(text, str):
        raise TypeError(f"range must be a str, not {type(text).__name__}")
    return tuple(_parse_set(part) for part in text.split("||"))


def _matches(comparator, version):
    if comparator.op == "*":
        return True
    if comparator.op == "never":
        return False
    return _COMPARE[comparator.op](version, comparator.version)


def _set_matches(comparators, version):
    if version.prerelease:
        # A prerelease only matches if the set names a prerelease on the same core.
        if not any(
            c.allow_pre
            and c.version is not None
            and c.version.prerelease
            and c.version.core == version.core
            for c in comparators
        ):
            return False
    return all(_matches(c, version) for c in comparators)


def _range_matches(sets, version):
    return any(_set_matches(comparators, version) for comparators in sets)


def satisfies(version, range):
    """Return True if ``version`` (a Version or string) is in ``range``.

    Raises ValueError for an invalid version string or an invalid range.
    """
    if not isinstance(version, Version):
        version = Version.parse(version)
    return _range_matches(_parse_range(range), version)


def max_satisfying(versions, range):
    """Return the highest of ``versions`` in ``range``, as given, or None.

    Strings that are not valid versions are skipped. Among versions of equal
    precedence (differing only in build metadata) the first one wins.
    """
    sets = _parse_range(range)
    best = None
    for text in versions:
        try:
            version = Version.parse(text)
        except ValueError:
            continue
        if _range_matches(sets, version) and (best is None or version > best[0]):
            best = (version, text)
    return None if best is None else best[1]
