"""Range parsing and matching (``satisfies``, ``max_satisfying``)."""

import operator

from .version import Version

_OPS = {
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
    "=": operator.eq,
}
_WILDCARDS = ("x", "X", "*")

# 0.0.0-0 is the lowest possible version, so "< 0.0.0-0" matches nothing.
_NOTHING = ("<", Version(0, 0, 0, (0,)))


def _upper_bound(major, minor, patch):
    """Exclusive bound: the lowest prerelease of the given version."""
    return Version(major, minor, patch, (0,))


class _Set:
    """A comparator set: AND of comparators plus the prerelease opt-ins."""

    def __init__(self):
        self.comparators = []  # (op, Version)
        self.optins = []  # (major, minor, patch) of user-written prereleases

    def add(self, op, version, user=True):
        self.comparators.append((op, version))
        if user and version.prerelease:
            self.optins.append((version.major, version.minor, version.patch))

    def matches(self, version):
        if not all(_OPS[op](version, bound) for op, bound in self.comparators):
            return False
        if version.prerelease:
            return (version.major, version.minor, version.patch) in self.optins
        return True


def _parse_partial(text):
    """Return (numbers, full_version_or_None); numbers has 0-3 ints."""
    if not text:
        raise ValueError("missing version")
    if "-" in text or "+" in text:
        full = Version.parse(text)
        return [full.major, full.minor, full.patch], full
    parts = text.split(".")
    if len(parts) > 3:
        raise ValueError(f"invalid version: {text!r}")
    numbers = []
    wildcard = False
    for part in parts:
        if part in _WILDCARDS:
            wildcard = True
        elif (
            wildcard
            or not part.isascii()
            or not part.isdigit()
            or (len(part) > 1 and part[0] == "0")
        ):
            raise ValueError(f"invalid version: {text!r}")
        else:
            numbers.append(int(part))
    if len(numbers) == 3:
        return numbers, Version(*numbers)
    return numbers, None


def _span(numbers):
    """Bounds of a 1- or 2-number partial: (lower, exclusive upper)."""
    if len(numbers) == 1:
        return Version(numbers[0], 0, 0), _upper_bound(numbers[0] + 1, 0, 0)
    return (
        Version(numbers[0], numbers[1], 0),
        _upper_bound(numbers[0], numbers[1] + 1, 0),
    )


def _add_comparator(rset, op, text):
    numbers, full = _parse_partial(text)
    if full is not None:
        rset.add(op or "=", full)
        return
    if not numbers:  # lone wildcard
        if op in ("<", ">"):
            rset.add(*_NOTHING, user=False)
        return
    low, high = _span(numbers)
    if op in (None, "="):
        rset.add(">=", low, user=False)
        rset.add("<", high, user=False)
    elif op == ">=":
        rset.add(">=", low, user=False)
    elif op == ">":
        rset.add(">=", Version(high.major, high.minor, high.patch), user=False)
    elif op == "<":
        rset.add("<", _upper_bound(low.major, low.minor, low.patch), user=False)
    else:  # "<="
        rset.add("<", high, user=False)


def _add_caret_tilde(rset, sign, text):
    numbers, full = _parse_partial(text)
    if full is None:
        raise ValueError(f"{sign} requires a full version: {text!r}")
    major, minor, patch = numbers
    if sign == "~":
        high = _upper_bound(major, minor + 1, 0)
    elif major > 0:
        high = _upper_bound(major + 1, 0, 0)
    elif minor > 0:
        high = _upper_bound(0, minor + 1, 0)
    else:
        high = _upper_bound(0, 0, patch + 1)
    rset.add(">=", full)
    rset.add("<", high, user=False)


def _add_hyphen(rset, low_text, high_text):
    low_numbers, low_full = _parse_partial(low_text)
    high_numbers, high_full = _parse_partial(high_text)
    if low_full is not None:
        rset.add(">=", low_full)
    elif low_numbers:
        rset.add(">=", _span(low_numbers)[0], user=False)
    if high_full is not None:
        rset.add("<=", high_full)
    elif high_numbers:
        rset.add("<", _span(high_numbers)[1], user=False)


def _parse_set(text):
    rset = _Set()
    tokens = text.split()
    if "-" in tokens:
        if len(tokens) != 3 or tokens[1] != "-":
            raise ValueError(f"invalid hyphen range: {text!r}")
        _add_hyphen(rset, tokens[0], tokens[2])
        return rset
    for token in tokens:
        if token[0] in "^~":
            _add_caret_tilde(rset, token[0], token[1:])
            continue
        op = next((c for c in (">=", "<=", "<", ">", "=") if token.startswith(c)), None)
        _add_comparator(rset, op, token[len(op):] if op else token)
    return rset


class Range:
    """A parsed range: an OR of comparator sets."""

    def __init__(self, text):
        if not isinstance(text, str):
            raise ValueError("range must be a string")
        self._sets = [_parse_set(part) for part in text.split("||")]

    def matches(self, version):
        return any(s.matches(version) for s in self._sets)


def satisfies(version, range):
    """Whether ``version`` (Version or str) satisfies ``range``."""
    if not isinstance(version, Version):
        version = Version.parse(version)
    return Range(range).matches(version)


def max_satisfying(versions, range):
    """Highest version string satisfying ``range``, or ``None``."""
    parsed_range = Range(range)
    best, best_version = None, None
    for text in versions:
        try:
            version = Version.parse(text)
        except ValueError:
            continue
        if parsed_range.matches(version) and (
            best_version is None or version > best_version
        ):
            best, best_version = text, version
    return best


def sort_versions(versions):
    """Version strings sorted ascending by precedence (stable)."""
    return sorted(versions, key=Version.parse)
