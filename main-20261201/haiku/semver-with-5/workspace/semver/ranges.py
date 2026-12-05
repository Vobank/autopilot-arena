"""Range expressions: parsing and matching, with the SemVer 2.0 prerelease rule."""

import operator
import re
from collections import namedtuple
from functools import lru_cache

from .version import Version

_OPERATORS = ("<=", ">=", "<", ">", "=")
_WILDCARDS = ("x", "X", "*")
_NUMBER = re.compile(r"0|[1-9][0-9]*")
_COMPARE = {
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
    "=": operator.eq,
}
_NOTHING = "nothing"  # a bound no version satisfies, as in "<*"
_FULL, _PARTIAL, _ANY = "full", "partial", "any"

# op: a key of _COMPARE or _NOTHING. user_pre: the user wrote a prerelease in this comparator
# (generated bounds such as "<1.3.0-0" never do).
_Bound = namedtuple("_Bound", "op version user_pre")


def _core(version):
    return (version.major, version.minor, version.patch)


def _pad(numbers):
    return tuple(numbers) + (0,) * (3 - len(numbers))


def _bump(numbers):
    """The first version past what a partial version names: 1 -> 2.0.0, 1.2 -> 1.3.0."""
    if len(numbers) == 1:
        return (numbers[0] + 1, 0, 0)
    return (numbers[0], numbers[1] + 1, 0)


def _parse_body(body):
    """Classify the version part of a comparator: ('any', None), ('full', Version) or ('partial', numbers)."""
    if body in _WILDCARDS:
        return _ANY, None
    if "-" in body or "+" in body:  # prerelease or build: full versions only
        return _FULL, Version.parse(body)
    parts = body.split(".")
    if len(parts) > 3:
        raise ValueError(f"invalid version in range: {body!r}")
    numbers, wildcard = [], False
    for part in parts:
        if part in _WILDCARDS:
            wildcard = True
        elif wildcard or not _NUMBER.fullmatch(part):
            raise ValueError(f"invalid version in range: {body!r}")
        else:
            numbers.append(int(part))
    if not numbers:
        return _ANY, None
    if len(numbers) == 3:
        return _FULL, Version(*numbers)
    return _PARTIAL, tuple(numbers)


def _full_version(body, sigil):
    kind, value = _parse_body(body)
    if kind != _FULL:
        raise ValueError(f"'{sigil}' needs a full version: {body!r}")
    return value


def _comparator_bounds(op, body):
    kind, value = _parse_body(body)
    if kind == _ANY:
        return [_Bound(_NOTHING, None, False)] if op in ("<", ">") else []
    if kind == _FULL:
        return [_Bound(op or "=", value, bool(value.prerelease))]
    low = Version(*_pad(value))
    high = Version(*_bump(value))
    if op == ">=":
        return [_Bound(">=", low, False)]
    if op == ">":
        return [_Bound(">=", high, False)]
    if op == "<":
        return [_Bound("<", Version(*_pad(value), prerelease=(0,)), False)]
    if op == "<=":
        return [_Bound("<", Version(*_bump(value), prerelease=(0,)), False)]
    return [_Bound(">=", low, False), _Bound("<", Version(*_bump(value), prerelease=(0,)), False)]


def _caret_bounds(body):
    version = _full_version(body, "^")
    if version.major:
        high = (version.major + 1, 0, 0)
    elif version.minor:
        high = (0, version.minor + 1, 0)
    else:
        high = (0, 0, version.patch + 1)
    return [
        _Bound(">=", version, bool(version.prerelease)),
        _Bound("<", Version(*high, prerelease=(0,)), False),
    ]


def _tilde_bounds(body):
    version = _full_version(body, "~")
    high = (version.major, version.minor + 1, 0)
    return [
        _Bound(">=", version, bool(version.prerelease)),
        _Bound("<", Version(*high, prerelease=(0,)), False),
    ]


def _hyphen_bounds(low_text, high_text):
    bounds = []
    kind, value = _parse_body(low_text)
    if kind == _FULL:
        bounds.append(_Bound(">=", value, bool(value.prerelease)))
    elif kind == _PARTIAL:
        bounds.append(_Bound(">=", Version(*_pad(value)), False))
    kind, value = _parse_body(high_text)
    if kind == _FULL:
        bounds.append(_Bound("<=", value, bool(value.prerelease)))
    elif kind == _PARTIAL:
        bounds.append(_Bound("<", Version(*_bump(value), prerelease=(0,)), False))
    return bounds


def _parse_comparator(token):
    if token.startswith("^"):
        return _caret_bounds(token[1:])
    if token.startswith("~"):
        return _tilde_bounds(token[1:])
    op = next((candidate for candidate in _OPERATORS if token.startswith(candidate)), "")
    return _comparator_bounds(op, token[len(op):])


_ASCII_SPACE = re.compile(r"[ \t\n\r\f\v]+")


def _parse_set(text):
    tokens = [token for token in _ASCII_SPACE.split(text) if token]
    if len(tokens) == 3 and tokens[1] == "-":
        return tuple(_hyphen_bounds(tokens[0], tokens[2]))
    return tuple(bound for token in tokens for bound in _parse_comparator(token))


def _bound_matches(bound, version):
    if bound.op == _NOTHING:
        return False
    return _COMPARE[bound.op](version, bound.version)


def _set_matches(bounds, version):
    if not all(_bound_matches(bound, version) for bound in bounds):
        return False
    if not version.prerelease:
        return True
    # A prerelease is admitted only if the user named a prerelease on the same major.minor.patch.
    return any(bound.user_pre and _core(bound.version) == _core(version) for bound in bounds)


class Range:
    """A parsed range: an OR of AND-sets, each a tuple of bounds. An empty set means any version."""

    __slots__ = ("_sets",)

    def __init__(self, text):
        self._sets = tuple(_parse_set(part) for part in text.split("||"))

    def matches(self, version):
        return any(_set_matches(bounds, version) for bounds in self._sets)


@lru_cache(maxsize=256)
def _cached_range(text):
    return Range(text)


def compile_range(text):
    """Parse a range string (cached); raise ValueError if it is not a valid range."""
    if not isinstance(text, str):
        raise ValueError(f"range must be a string: {text!r}")
    return _cached_range(text)


def satisfies(version, range_text):
    """True if the version (a Version or a string) satisfies the range."""
    if not isinstance(version, Version):
        version = Version.parse(version)
    return compile_range(range_text).matches(version)
