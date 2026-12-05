"""Version ranges: parsing node-semver style range expressions and matching them."""

import functools
import operator
import re

from .version import Version, _NUMERIC

__all__ = ["satisfies"]

_WILDCARDS = frozenset(("x", "X", "*"))
_COMPARATOR = re.compile(r"(<=|>=|<|>|=)?(.*)", re.DOTALL)
_OPERATORS = {
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
    "=": operator.eq,
}
_ZERO_PRERELEASE = (0,)  # the "-0" of a generated bound, sorts below every real prerelease


class _Comparator:
    """One bound: ``op`` against ``version``.

    ``user_pre`` is true when the user wrote a prerelease version here (not a generated bound);
    only such comparators let a prerelease version satisfy their set.
    """

    __slots__ = ("op", "version", "user_pre")

    def __init__(self, op, version=None, user_pre=False):
        self.op = op
        self.version = version
        self.user_pre = user_pre

    def matches(self, candidate):
        if self.op == "never":
            return False
        return _OPERATORS[self.op](candidate, self.version)


def _parse_partial(text):
    """Parse a version or a partial version (``1``, ``1.2``, ``1.x``, ``*``...).

    Returns ``(numbers, full)``: the leading numbers, and the ``Version`` when the text is a
    complete version (three numbers, no wildcard), else ``None``. A prerelease or build is only
    allowed on a complete version.
    """
    if "-" in text or "+" in text:
        full = Version.parse(text)
        return full.core, full
    parts = text.split(".")
    if len(parts) > 3:
        raise ValueError(f"too many parts in version: {text!r}")
    numbers = []
    seen_wildcard = False
    for part in parts:
        if part in _WILDCARDS:
            seen_wildcard = True
        elif seen_wildcard:
            raise ValueError(f"a number cannot follow a wildcard: {text!r}")
        elif _NUMERIC.fullmatch(part):
            numbers.append(int(part))
        else:
            raise ValueError(f"invalid version part {part!r} in {text!r}")
    full = None
    if len(numbers) == 3:
        full = Version(*numbers)
    return tuple(numbers), full


def _bump(numbers, index):
    """Increase the number at ``index`` and zero everything after it."""
    result = list(numbers) + [0] * (3 - len(numbers))
    result[index] += 1
    for i in range(index + 1, 3):
        result[i] = 0
    return result


def _partial_bounds(op, numbers):
    """Comparators for a partial version (one or two numbers) under ``op``."""
    k = len(numbers)
    low = Version(*(list(numbers) + [0] * (3 - k)))
    high = Version(*_bump(numbers, k - 1))
    low_pre = Version(*low.core, prerelease=_ZERO_PRERELEASE)
    high_pre = Version(*high.core, prerelease=_ZERO_PRERELEASE)
    if op in (None, "="):
        return [_Comparator(">=", low), _Comparator("<", high_pre)]
    if op == ">=":
        return [_Comparator(">=", low)]
    if op == ">":
        return [_Comparator(">=", high)]
    if op == "<":
        return [_Comparator("<", low_pre)]
    return [_Comparator("<", high_pre)]  # "<="


def _comparators(token):
    """Comparators for one whitespace-free token such as ``>=1.2`` or ``1.x``."""
    op, body = _COMPARATOR.fullmatch(token).groups()
    if body == "":
        raise ValueError(f"operator without a version: {token!r}")

    numbers, full = _parse_partial(body)
    if full is not None:
        return [_Comparator(op or "=", full, bool(full.prerelease))]
    if not numbers:  # "*", "x", "X" in any spelling
        return [_Comparator("never")] if op in (">", "<") else []
    return _partial_bounds(op, numbers)


def _caret(text):
    _, full = _parse_partial(text)
    if full is None:
        raise ValueError(f"caret ranges need a full version: ^{text}")
    major, minor, patch = full.core
    if major > 0:
        high = Version(major + 1, 0, 0, prerelease=_ZERO_PRERELEASE)
    elif minor > 0:
        high = Version(0, minor + 1, 0, prerelease=_ZERO_PRERELEASE)
    else:
        high = Version(0, 0, patch + 1, prerelease=_ZERO_PRERELEASE)
    return [_Comparator(">=", full, bool(full.prerelease)), _Comparator("<", high)]


def _tilde(text):
    _, full = _parse_partial(text)
    if full is None:
        raise ValueError(f"tilde ranges need a full version: ~{text}")
    major, minor, _ = full.core
    high = Version(major, minor + 1, 0, prerelease=_ZERO_PRERELEASE)
    return [_Comparator(">=", full, bool(full.prerelease)), _Comparator("<", high)]


def _hyphen(low_text, high_text):
    comparators = []
    low_numbers, low_full = _parse_partial(low_text)
    if low_full is not None:
        comparators.append(_Comparator(">=", low_full, bool(low_full.prerelease)))
    elif low_numbers:
        comparators.extend(_partial_bounds(">=", low_numbers))

    high_numbers, high_full = _parse_partial(high_text)
    if high_full is not None:
        comparators.append(_Comparator("<=", high_full, bool(high_full.prerelease)))
    elif high_numbers:
        comparators.extend(_partial_bounds("<=", high_numbers))
    return comparators


def _parse_set(tokens):
    if not tokens:
        return ()
    if "-" in tokens:
        if len(tokens) != 3 or tokens[1] != "-":
            raise ValueError(f"a hyphen range must be exactly 'A - B': {' '.join(tokens)!r}")
        return tuple(_hyphen(tokens[0], tokens[2]))

    comparators = []
    for token in tokens:
        if token[0] == "^":
            comparators.extend(_caret(token[1:]))
        elif token[0] == "~":
            comparators.extend(_tilde(token[1:]))
        else:
            comparators.extend(_comparators(token))
    return tuple(comparators)


@functools.lru_cache(maxsize=256)
def _parse_range(text):
    """Parse a range into a tuple of comparator sets (OR); an empty set is "any version"."""
    if not isinstance(text, str):
        raise TypeError(f"range must be a string, not {type(text).__name__}")
    return tuple(_parse_set(part.split()) for part in text.split("||"))


def _set_matches(comparators, version):
    if not comparators:
        return True
    if not all(c.matches(version) for c in comparators):
        return False
    if not version.prerelease:
        return True
    return any(c.user_pre and c.version.core == version.core for c in comparators)


def satisfies(version, range_text):
    """Return True if ``version`` (a Version or a string) satisfies ``range_text``."""
    if not isinstance(version, Version):
        version = Version.parse(version)
    sets = _parse_range(range_text)
    return any(_set_matches(comparators, version) for comparators in sets)
