"""Version ranges: comparator sets joined by ``||``, with npm-style syntax."""

import operator
import re
from collections import namedtuple
from functools import lru_cache

from ._version import Version

__all__ = ["satisfies", "max_satisfying"]

_WILDCARDS = frozenset(("*", "x", "X"))
_NUM_RE = re.compile(r"0|[1-9][0-9]*")
_OPERATORS = {
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
    "=": operator.eq,
}
_OP_RE = re.compile(r"(<=|>=|<|>|=)?(.*)", re.DOTALL)

# op is one of the _OPERATORS keys, or "never" (matches nothing, version is None).
# allows_pre: the comparator was written by the user and carries a prerelease,
# so it lets prereleases of its own MAJOR.MINOR.PATCH into the set.
_Comparator = namedtuple("_Comparator", "op version allows_pre")
_NEVER = _Comparator("never", None, False)


def _lower_bound(version):
    return _Comparator(">=", version, bool(version.prerelease))


def _below(version):
    """``<X.Y.Z-0``: the generated bound that excludes every prerelease of X.Y.Z.

    Generated bounds never count for the prerelease rule (allows_pre is False).
    """
    return _Comparator("<", Version(version.major, version.minor, version.patch, (0,)), False)


def _numeric_prefix(parts):
    """Count the leading numeric parts of a partial version; wildcards must trail."""
    if len(parts) > 3:
        raise ValueError("too many version parts")
    count = 0
    for part in parts:
        if part in _WILDCARDS:
            break
        if not _NUM_RE.fullmatch(part):
            raise ValueError(f"invalid version part: {part!r}")
        count += 1
    if any(part not in _WILDCARDS for part in parts[count:]):
        raise ValueError("a number cannot follow a wildcard")
    return count


def _bound(text):
    """Classify a plain version text (no operator) used as a range bound.

    Returns None for "any", ("full", Version) or ("partial", lower, upper),
    where lower is the first version of the partial and upper the first one after it.
    """
    if text in _WILDCARDS:
        return None
    if "-" in text or "+" in text:
        return ("full", Version.parse(text))
    parts = text.split(".")
    count = _numeric_prefix(parts)
    if count == 0:
        return None
    if count == 3:
        return ("full", Version.parse(text))
    numbers = [int(p) for p in parts[:count]] + [0] * (3 - count)
    if count == 1:
        lower = Version(numbers[0], 0, 0)
        upper = Version(numbers[0] + 1, 0, 0)
    else:
        lower = Version(numbers[0], numbers[1], 0)
        upper = Version(numbers[0], numbers[1] + 1, 0)
    return ("partial", lower, upper)


def _partial_comparators(op, lower, upper):
    if op in (None, "="):
        return [_lower_bound(lower), _below(upper)]
    if op == ">=":
        return [_lower_bound(lower)]
    if op == ">":
        return [_lower_bound(upper)]
    if op == "<":
        return [_below(lower)]
    return [_below(upper)]  # "<="


def _comparator(text):
    """Parse one comparator token (no whitespace) into a list of _Comparator."""
    if text[:1] in ("^", "~"):
        version = Version.parse(text[1:])  # full version required
        if text[0] == "^":
            if version.major:
                upper = Version(version.major + 1, 0, 0, (0,))
            elif version.minor:
                upper = Version(0, version.minor + 1, 0, (0,))
            else:
                upper = Version(0, 0, version.patch + 1, (0,))
        else:
            upper = Version(version.major, version.minor + 1, 0, (0,))
        return [_lower_bound(version), _below(upper)]

    op, rest = _OP_RE.fullmatch(text).groups()
    if rest == "":
        raise ValueError(f"operator without a version: {text!r}")
    if rest in _WILDCARDS:
        return [_NEVER] if op in ("<", ">") else []
    if "-" in rest or "+" in rest:
        bound = ("full", Version.parse(rest))  # a prerelease or build needs a full version
    else:
        bound = _bound(rest)
    if bound is None:
        return [_NEVER] if op in ("<", ">") else []
    if bound[0] == "full":
        version = bound[1]
        return [_Comparator(op or "=", version, bool(version.prerelease))]
    return _partial_comparators(op, bound[1], bound[2])


def _hyphen(low_text, high_text):
    comparators = []
    low = _bound(low_text)
    if low is not None:
        comparators.append(_lower_bound(low[1]))  # full or partial: both start at low[1]
    high = _bound(high_text)
    if high is not None:
        if high[0] == "full":
            comparators.append(_Comparator("<=", high[1], bool(high[1].prerelease)))
        else:
            comparators.append(_below(high[2]))
    return comparators


def _parse_set(text):
    tokens = text.split()
    if not tokens:
        return ()
    if "-" in tokens:
        if len(tokens) != 3 or tokens[1] != "-":
            raise ValueError(f"invalid hyphen range: {text!r}")
        return tuple(_hyphen(tokens[0], tokens[2]))
    comparators = []
    for token in tokens:
        comparators.extend(_comparator(token))
    return tuple(comparators)


@lru_cache(maxsize=256)
def _parse_range(text):
    return tuple(_parse_set(part) for part in text.split("||"))


def _comparator_matches(comparator, version):
    if comparator.op == "never":
        return False
    return _OPERATORS[comparator.op](version, comparator.version)


def _set_matches(comparators, version):
    if not all(_comparator_matches(c, version) for c in comparators):
        return False
    if version.prerelease:
        core = (version.major, version.minor, version.patch)
        return any(
            c.allows_pre and (c.version.major, c.version.minor, c.version.patch) == core
            for c in comparators
        )
    return True


def _range_matches(sets, version):
    return any(_set_matches(s, version) for s in sets)


def _parse_checked(range_text):
    if not isinstance(range_text, str):
        raise ValueError(f"range must be a string, got {type(range_text).__name__}")
    return _parse_range(range_text)


def satisfies(version, range_text):
    """Return True if ``version`` (a Version or string) satisfies the range."""
    sets = _parse_checked(range_text)
    if not isinstance(version, Version):
        version = Version.parse(version)
    return _range_matches(sets, version)


def max_satisfying(versions, range_text):
    """Return the highest of ``versions`` that satisfies the range, as given, or None.

    Strings that are not valid versions are skipped.
    """
    sets = _parse_checked(range_text)
    best_text = None
    best = None
    for text in versions:
        try:
            version = Version.parse(text)
        except ValueError:
            continue
        if best is not None and version <= best:
            continue
        if _range_matches(sets, version):
            best_text, best = text, version
    return best_text
