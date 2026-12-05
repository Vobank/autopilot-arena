"""Version ranges: comparator sets joined by ``||``, comparators joined by whitespace."""

import operator
import re

from .version import Version, to_int

_WILDCARDS = frozenset({"x", "X", "*"})
_NUMBER_RE = re.compile(r"0|[1-9][0-9]*")
_COMPARATOR_RE = re.compile(r"(<=|>=|<|>|=|\^|~)?(.*)", re.DOTALL)
_OPS = {
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
    "=": operator.eq,
}
_NEVER = "never"  # a bound that no version satisfies (for "<*" and ">*")


def _pre0(version):
    """The same core as ``version`` with the lowest prerelease, ``-0``."""
    return Version(version.major, version.minor, version.patch, (0,))


def _parse_number(text):
    if _NUMBER_RE.fullmatch(text) is None:
        raise ValueError(f"invalid number in range: {text!r}")
    return to_int(text)


def _parse_base(text):
    """Parse the version part of a comparator.

    Returns ``(version, 3)`` for a full version, or ``(numbers, level)`` for a partial one,
    where ``numbers`` is a list of three entries (``None`` for a wildcard) and ``level`` is
    the count of numeric parts (0 to 2).
    """
    if "-" in text or "+" in text:
        # Only full versions may carry a prerelease or build; Version.parse rejects the rest.
        return Version.parse(text), 3

    parts = text.split(".")
    if len(parts) > 3:
        raise ValueError(f"too many parts in version: {text!r}")
    numbers = []
    for part in parts:
        if part in _WILDCARDS:
            numbers.append(None)
        elif None in numbers:
            raise ValueError(f"a number cannot follow a wildcard: {text!r}")
        else:
            numbers.append(_parse_number(part))
    numbers += [None] * (3 - len(numbers))

    level = sum(1 for n in numbers if n is not None)
    if level == 3:
        return Version(*numbers), 3
    return numbers, level


def _partial_span(numbers, level):
    """The lowest version a partial one covers, and the first version after its range."""
    major = numbers[0]
    if level == 1:
        return Version(major, 0, 0), Version(major + 1, 0, 0)
    minor = numbers[1]
    return Version(major, minor, 0), Version(major, minor + 1, 0)


def _compile_comparator(token):
    """Turn one comparator into ``(bounds, user_versions)``.

    ``bounds`` is a list of ``(op, version)`` pairs that must all hold (an empty list means
    any version). ``user_versions`` lists the full versions the user wrote, for the prerelease rule.
    """
    match = _COMPARATOR_RE.fullmatch(token)
    op, text = match.group(1) or "", match.group(2)

    if op in ("^", "~"):
        version, level = _parse_base(text)
        if level != 3:
            raise ValueError(f"{op} needs a full version: {token!r}")
        if op == "^":
            if version.major > 0:
                upper = Version(version.major + 1, 0, 0)
            elif version.minor > 0:
                upper = Version(0, version.minor + 1, 0)
            else:
                upper = Version(0, 0, version.patch + 1)
        else:
            upper = Version(version.major, version.minor + 1, 0)
        return [(">=", version), ("<", _pre0(upper))], [version]

    if text in _WILDCARDS and op in ("", "="):
        return [], []  # a lone "*", "x" or "X": any version

    base, level = _parse_base(text)
    if level == 3:
        return [(op or "=", base)], [base]

    numbers = base
    if level == 0:  # "<*" and ">*" match nothing, the other operators match any version
        if op in (">", "<"):
            return [(_NEVER, None)], []
        return [], []

    lowest, after = _partial_span(numbers, level)
    if op in ("", "="):
        bounds = [(">=", lowest), ("<", _pre0(after))]
    elif op == ">=":
        bounds = [(">=", lowest)]
    elif op == ">":
        bounds = [(">=", after)]
    elif op == "<":
        bounds = [("<", _pre0(lowest))]
    else:  # "<="
        bounds = [("<", _pre0(after))]
    return bounds, []


def _compile_hyphen(low_text, high_text):
    """``A - B``: ``>=A <=B``, with partial bounds filled or exclusive as described in the docs."""
    bounds, users = [], []

    low, level = _parse_base(low_text)
    if level == 3:
        bounds.append((">=", low))
        users.append(low)
    elif level > 0:
        bounds.append((">=", _partial_span(low, level)[0]))

    high, level = _parse_base(high_text)
    if level == 3:
        bounds.append(("<=", high))
        users.append(high)
    elif level > 0:
        bounds.append(("<", _pre0(_partial_span(high, level)[1])))

    return bounds, users


class _ComparatorSet:
    """Comparators joined by whitespace (AND), with the prerelease rule applied."""

    __slots__ = ("bounds", "prerelease_cores")

    def __init__(self, bounds, user_versions):
        self.bounds = bounds
        # Cores (MAJOR.MINOR.PATCH) of the prerelease versions the user wrote in this set.
        self.prerelease_cores = {
            (v.major, v.minor, v.patch) for v in user_versions if v.prerelease
        }

    def matches(self, version):
        if any(op == _NEVER for op, _ in self.bounds):
            return False
        if not all(_OPS[op](version, bound) for op, bound in self.bounds):
            return False
        if version.prerelease:
            return (version.major, version.minor, version.patch) in self.prerelease_cores
        return True


class _AnySet:
    """An empty set: any version."""

    __slots__ = ()

    def matches(self, version):
        return True


_ANY = _AnySet()


_ASCII_SPACE_RE = re.compile(r"[ \t\n\r\f\v]+")  # str.split() would also split on Unicode spaces


def _compile_set(text):
    tokens = [t for t in _ASCII_SPACE_RE.split(text) if t]
    if not tokens:
        return _ANY
    if "-" in tokens:
        if len(tokens) != 3 or tokens[1] != "-":
            raise ValueError(f"a hyphen range must be 'A - B' on its own: {text!r}")
        bounds, users = _compile_hyphen(tokens[0], tokens[2])
        return _ComparatorSet(bounds, users)

    bounds, users = [], []
    for token in tokens:
        try:
            token_bounds, token_users = _compile_comparator(token)
        except ValueError as error:
            raise ValueError(f"invalid comparator {token!r} in range: {error}") from None
        bounds.extend(token_bounds)
        users.extend(token_users)
    return _ComparatorSet(bounds, users)


def parse_range(text):
    """Compile a range into a list of sets. Raises ValueError if the range is invalid."""
    if not isinstance(text, str):
        raise ValueError(f"range must be a string, not {type(text).__name__}")
    return [_compile_set(part) for part in text.split("||")]


def satisfies(version, range_text):
    """Return True if ``version`` (a Version or a string) is in the range ``range_text``."""
    if not isinstance(version, Version):
        version = Version.parse(version)
    return any(s.matches(version) for s in parse_range(range_text))
