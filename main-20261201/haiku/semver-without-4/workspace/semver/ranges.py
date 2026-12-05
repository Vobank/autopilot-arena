"""Range matching: ``satisfies`` and ``max_satisfying``.

A range is comparator sets joined by ``||``; a set is comparators joined by
whitespace (AND). Each comparator is compiled once into plain bounds
``(operator, Version)`` that a candidate version must meet.
"""

import operator
import re
from dataclasses import dataclass
from functools import lru_cache

from .version import Version

_NUMBER = re.compile(r"0|[1-9][0-9]*")
_WILDCARDS = frozenset({"x", "X", "*"})
_COMPARATOR = re.compile(r"(<=|>=|<|>|=|\^|~)?(.*)", re.DOTALL)
_BOUND_OPERATORS = {
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
    "=": operator.eq,
}


@dataclass(frozen=True)
class _Set:
    never: bool  # True when the set can match nothing (e.g. "<*")
    bounds: tuple  # ((op, Version), ...): all must hold
    cores: frozenset  # (major, minor, patch) of user-written prerelease versions


def _parse_version_part(text):
    """Parse a possibly partial version.

    Returns ``(version, parts)``: ``version`` is a Version when the text is a
    complete version, otherwise None; ``parts`` is ``[major, minor, patch]``
    with None for a wildcard or a missing number.
    """
    if "-" in text or "+" in text:
        # Partial versions cannot carry a prerelease or build; Version.parse rejects them.
        version = Version.parse(text)
        return version, [version.major, version.minor, version.patch]

    pieces = text.split(".")
    if len(pieces) > 3:
        raise ValueError(f"invalid version {text!r}")
    parts = []
    for piece in pieces:
        if piece in _WILDCARDS:
            parts.append(None)
        elif _NUMBER.fullmatch(piece) and None not in parts:
            parts.append(int(piece))
        else:
            raise ValueError(f"invalid version {text!r}")
    parts += [None] * (3 - len(parts))
    if None in parts:
        return None, parts
    return Version(*parts), parts


def _partial_bounds(op, parts):
    """Bounds for a partial version with no operator, or with ``=``, ``>``, ``>=``, ``<``, ``<=``."""
    if parts[0] is None:  # "*", "x" or "X" stands for any version
        if op in ("<", ">"):
            return None  # nothing is less than or greater than every version
        return ()

    prefix = [p for p in parts if p is not None]
    pad = [0] * (3 - len(prefix))
    floor = Version(*prefix, *pad)
    gap = Version(*prefix, *pad, prerelease=(0,))  # the "-0" bound
    bumped = prefix[:-1] + [prefix[-1] + 1]
    ceiling = Version(*bumped, *pad)
    ceiling_gap = Version(*bumped, *pad, prerelease=(0,))

    if op in ("", "="):
        return ((">=", floor), ("<", ceiling_gap))
    if op == ">=":
        return ((">=", floor),)
    if op == ">":
        return ((">=", ceiling),)
    if op == "<":
        return (("<", gap),)
    return (("<", ceiling_gap),)  # "<="


def _caret(version):
    if version.major:
        upper = Version(version.major + 1, 0, 0, (0,))
    elif version.minor:
        upper = Version(0, version.minor + 1, 0, (0,))
    else:
        upper = Version(0, 0, version.patch + 1, (0,))
    return ((">=", version), ("<", upper))


def _tilde(version):
    upper = Version(version.major, version.minor + 1, 0, (0,))
    return ((">=", version), ("<", upper))


def _compile_comparator(op, text):
    """Compile one comparator into ``(bounds_or_None, user_versions)``.

    ``bounds`` is None when the comparator matches nothing. ``user_versions``
    holds the complete versions the user wrote, used for the prerelease rule.
    """
    version, parts = _parse_version_part(text)
    if op in ("^", "~"):
        if version is None:
            raise ValueError(f"{op} requires a full version: {text!r}")
        bounds = _caret(version) if op == "^" else _tilde(version)
        return bounds, (version,)
    if version is not None:
        return ((op or "=", version),), (version,)
    return _partial_bounds(op, parts), ()


def _compile_token(token):
    match = _COMPARATOR.fullmatch(token)
    return _compile_comparator(match.group(1) or "", match.group(2))


def _compile_set(text):
    tokens = text.split()
    if not tokens:
        return _Set(never=False, bounds=(), cores=frozenset())

    if "-" in tokens:
        if len(tokens) != 3 or tokens[1] != "-":
            raise ValueError(f"invalid hyphen range {text!r}")
        # "A - B" is exactly ">=A <=B", with partial bounds expanded as usual.
        compiled = [_compile_comparator(">=", tokens[0]), _compile_comparator("<=", tokens[2])]
    else:
        compiled = [_compile_token(t) for t in tokens]

    never = any(bounds is None for bounds, _ in compiled)
    bounds = tuple(b for bs, _ in compiled if bs for b in bs)
    users = [v for _, versions in compiled for v in versions]
    cores = frozenset(v.core for v in users if v.prerelease)
    return _Set(never=never, bounds=bounds, cores=cores)


@lru_cache(maxsize=256)
def _compile_range(text):
    return tuple(_compile_set(part) for part in text.split("||"))


def _set_matches(version, comparator_set):
    if comparator_set.never:
        return False
    if any(not _BOUND_OPERATORS[op](version, bound) for op, bound in comparator_set.bounds):
        return False
    # A prerelease only matches when a prerelease with the same core was written in this set.
    return not version.prerelease or version.core in comparator_set.cores


def _range_matches(version, compiled):
    return any(_set_matches(version, s) for s in compiled)


def satisfies(version, range_):
    """Return True if ``version`` (a Version or string) is in ``range_``.

    Raises ValueError for an invalid version string or an invalid range.
    """
    candidate = version if isinstance(version, Version) else Version.parse(version)
    return _range_matches(candidate, _compile_range(range_))


def max_satisfying(versions, range_):
    """Return the highest of ``versions`` that satisfies ``range_``, as given, or None.

    Strings that are not valid versions are skipped. Among versions of equal
    precedence, the first one in the input wins.
    """
    compiled = _compile_range(range_)
    best_text = None
    best = None
    for text in versions:
        try:
            candidate = Version.parse(text)
        except ValueError:
            continue
        if best is not None and candidate <= best:
            continue
        if _range_matches(candidate, compiled):
            best_text, best = text, candidate
    return best_text
