"""Version ranges: comparator sets joined by ``||``, matched with ``satisfies``."""

import functools
import operator
import re

from .version import MAX_DIGITS, Version

_WILDCARDS = frozenset({"*", "x", "X"})
_SPACE_RE = re.compile(r"[ \t\r\n]+")  # ASCII whitespace only
_PART_RE = re.compile(r"0|[1-9][0-9]*")
# Longest first, so "<=" is not read as "<" followed by "=1.2".
_OPERATORS = ("<=", ">=", "<", ">", "=", "^", "~")
_COMPARE = {
    "=": operator.eq,
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
}
# Sentinel bound for comparators that can never match (`<*`, `>*`).
_NEVER = "!"


def _parse_operand(text):
    """A full ``Version``, or a list of 3 numbers where None marks a wildcard.

    ``1`` -> [1, None, None]; ``*`` -> [None, None, None].
    """
    if "-" in text or "+" in text:
        return Version.parse(text)  # prerelease and build need a full version
    parts = text.split(".")
    if not 1 <= len(parts) <= 3:
        raise ValueError(f"invalid version: {text!r}")
    numbers = []
    wildcard_seen = False
    for part in parts:
        if part in _WILDCARDS:
            wildcard_seen = True
            numbers.append(None)
        elif wildcard_seen or not _PART_RE.fullmatch(part):
            raise ValueError(f"invalid version: {text!r}")
        elif len(part) > MAX_DIGITS:
            raise ValueError(f"version number too large: more than {MAX_DIGITS} digits")
        else:
            numbers.append(int(part))
    if len(numbers) == 3 and not wildcard_seen:
        return Version(*numbers)
    return numbers + [None] * (3 - len(numbers))


def _fill(numbers, prerelease=False):
    """Lower bound of a partial version: missing parts are zero."""
    major, minor, patch = (0 if n is None else n for n in numbers)
    return Version(major, minor, patch, (0,) if prerelease else ())


def _bump(numbers, prerelease):
    """First version past a partial one: ``1.2`` -> 1.3.0, ``1`` -> 2.0.0."""
    index = numbers.index(None)
    bumped = numbers[:index]
    bumped[-1] += 1
    return _fill(bumped + [None] * (3 - len(bumped)), prerelease)


def _caret_or_tilde(op, text):
    version = _parse_operand(text)
    if not isinstance(version, Version):
        raise ValueError(f"{op} needs a full version: {text!r}")
    if op == "~":
        upper = Version(version.major, version.minor + 1, 0, (0,))
    elif version.major:
        upper = Version(version.major + 1, 0, 0, (0,))
    elif version.minor:
        upper = Version(0, version.minor + 1, 0, (0,))
    else:
        upper = Version(0, 0, version.patch + 1, (0,))
    return [(">=", version), ("<", upper)], [version]


def _comparator(token):
    """Bounds and user-written full versions for one comparator token."""
    op = next((o for o in _OPERATORS if token.startswith(o)), None)
    text = token[len(op):] if op else token
    if op in ("^", "~"):
        return _caret_or_tilde(op, text)
    operand = _parse_operand(text)
    if isinstance(operand, Version):
        return [(op or "=", operand)], [operand]
    if all(n is None for n in operand):  # a wildcard: any version
        if op in (None, "=", ">=", "<="):
            return [], []
        return [(_NEVER, None)], []
    if op in (None, "="):
        return [(">=", _fill(operand)), ("<", _bump(operand, True))], []
    if op == ">=":
        return [(">=", _fill(operand))], []
    if op == "<":
        return [("<", _fill(operand, True))], []
    if op == "<=":
        return [("<", _bump(operand, True))], []
    return [(">=", _bump(operand, False))], []  # op == ">"


def _hyphen(low_text, high_text):
    low = _parse_operand(low_text)
    high = _parse_operand(high_text)
    bounds, written = [], []
    if isinstance(low, Version):
        bounds.append((">=", low))
        written.append(low)
    elif any(n is not None for n in low):
        bounds.append((">=", _fill(low)))
    if isinstance(high, Version):
        bounds.append(("<=", high))
        written.append(high)
    elif any(n is not None for n in high):
        bounds.append(("<", _bump(high, True)))
    return bounds, written


@functools.lru_cache(maxsize=256)
def _parse_set(text):
    """One comparator set (AND) -> (bounds, cores of user-written prereleases)."""
    tokens = [token for token in _SPACE_RE.split(text) if token]
    if len(tokens) == 3 and tokens[1] == "-":
        bounds, written = _hyphen(tokens[0], tokens[2])
    else:
        bounds, written = [], []
        for token in tokens:
            token_bounds, token_written = _comparator(token)
            bounds.extend(token_bounds)
            written.extend(token_written)
    cores = frozenset((v.major, v.minor, v.patch) for v in written if v.prerelease)
    return tuple(bounds), cores


@functools.lru_cache(maxsize=256)
def _parse_range(text):
    """A range (OR) -> tuple of parsed sets. ValueError if any part is invalid."""
    return tuple(_parse_set(part) for part in text.split("||"))


def _range(text):
    if not isinstance(text, str):
        raise TypeError(f"range must be a str, not {type(text).__name__}")
    return _parse_range(text)


def _matches(version, parsed_set):
    bounds, cores = parsed_set
    for op, bound in bounds:
        if op == _NEVER or not _COMPARE[op](version, bound):
            return False
    # A prerelease only satisfies a set that names the same core with a prerelease.
    if version.prerelease and (version.major, version.minor, version.patch) not in cores:
        return False
    return True


def _coerce(version):
    if isinstance(version, Version):
        return version
    if isinstance(version, str):
        return Version.parse(version)
    raise TypeError(f"version must be a Version or str, not {type(version).__name__}")


def satisfies(version, range_text):
    """True if ``version`` (Version or str) matches the range string."""
    parsed = _range(range_text)
    version = _coerce(version)
    return any(_matches(version, s) for s in parsed)


def max_satisfying(versions, range_text):
    """Highest of ``versions`` matching the range, as given; None if none match.

    Strings that are not valid versions are skipped. Among equal precedence
    the first one wins.
    """
    parsed = _range(range_text)
    best_text = None
    best = None
    for text in versions:
        if not isinstance(text, str):
            continue
        try:
            candidate = Version.parse(text)
        except ValueError:
            continue
        if best is not None and candidate <= best:
            continue
        if any(_matches(candidate, s) for s in parsed):
            best_text, best = text, candidate
    return best_text
