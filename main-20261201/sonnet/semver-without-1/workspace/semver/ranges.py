"""Range parsing and matching."""
import operator
import re

from .version import Version

_OPS = {"<": operator.lt, "<=": operator.le, ">": operator.gt,
        ">=": operator.ge, "=": operator.eq}
_TOKEN_RE = re.compile(r"(<=|>=|<|>|=|\^|~)?(.*)", re.S)
_NUMBER_RE = re.compile(r"0|[1-9][0-9]*")
_WILDCARDS = ("x", "X", "*")


class _Set:
    """One comparator set: tests are ANDed; pre_triples opt in prereleases."""

    def __init__(self):
        self.tests = []
        self.pre_triples = set()

    def add(self, op, bound, user=False):
        """Add a comparator; `user` marks one the user literally wrote."""
        self.tests.append((_OPS[op], bound))
        if user and bound.prerelease:
            self.pre_triples.add((bound.major, bound.minor, bound.patch))

    def add_never(self):
        self.tests.append((lambda v, _: False, None))

    def matches(self, v):
        if v.prerelease and (v.major, v.minor, v.patch) not in self.pre_triples:
            return False
        return all(fn(v, bound) for fn, bound in self.tests)


def _partial(text):
    """Parse a full or partial version -> (numbers, full Version or None).

    `numbers` are the leading specified numbers (0-3 of them).
    """
    try:
        return None, Version.parse(text)
    except ValueError:
        pass
    pieces = text.split(".")
    if len(pieces) > 3:
        raise ValueError(f"invalid range version: {text!r}")
    numbers = []
    wild = False
    for p in pieces:
        if p in _WILDCARDS:
            wild = True
        elif wild or not _NUMBER_RE.fullmatch(p):
            raise ValueError(f"invalid range version: {text!r}")
        else:
            numbers.append(int(p))
    return numbers, None


def _floor(numbers, pre=()):
    """Lowest version of a partial spec, optionally as a `-0` bound."""
    return Version(*numbers, *([0] * (3 - len(numbers))), pre)


def _next(numbers):
    """Exclusive `-0` upper bound of a 1- or 2-number spec."""
    if len(numbers) == 1:
        return Version(numbers[0] + 1, 0, 0, (0,))
    return Version(numbers[0], numbers[1] + 1, 0, (0,))


def _add_plain(s, op, text):
    numbers, full = _partial(text)
    if full:
        s.add(op, full, user=True)
    elif op == "=":
        if numbers:
            s.add(">=", _floor(numbers))
            s.add("<", _next(numbers))
    elif op == ">=":
        if numbers:
            s.add(">=", _floor(numbers))
    elif op == ">":
        if numbers:
            s.add(">=", _next(numbers))
        else:
            s.add_never()
    elif op == "<":
        if numbers:
            s.add("<", _floor(numbers, (0,)))
        else:
            s.add_never()
    elif op == "<=":
        if numbers:
            s.add("<", _next(numbers))


def _add_caret_tilde(s, op, text):
    v = Version.parse(text)  # full version required
    s.add(">=", v, user=True)
    if op == "~":
        upper = Version(v.major, v.minor + 1, 0, (0,))
    elif v.major:
        upper = Version(v.major + 1, 0, 0, (0,))
    elif v.minor:
        upper = Version(0, v.minor + 1, 0, (0,))
    else:
        upper = Version(0, 0, v.patch + 1, (0,))
    s.add("<", upper)


def _add_hyphen(s, low, high):
    numbers, full = _partial(low)
    s.add(">=", full or _floor(numbers), user=True)
    numbers, full = _partial(high)
    if full:
        s.add("<=", full, user=True)
    elif numbers:
        s.add("<", _next(numbers))


def _parse_set(text):
    s = _Set()
    tokens = text.split()
    if len(tokens) == 3 and tokens[1] == "-":
        _add_hyphen(s, tokens[0], tokens[2])
        return s
    for tok in tokens:
        op, rest = _TOKEN_RE.fullmatch(tok).groups()
        if op in ("^", "~"):
            _add_caret_tilde(s, op, rest)
        else:
            _add_plain(s, op or "=", rest)
    return s


class _Range:
    def __init__(self, text):
        if not isinstance(text, str):
            raise ValueError(f"invalid range: {text!r}")
        self.sets = [_parse_set(part) for part in text.split("||")]

    def matches(self, version):
        return any(s.matches(version) for s in self.sets)


def satisfies(version, range):
    """True if `version` (Version or str) satisfies the range string."""
    if not isinstance(version, Version):
        version = Version.parse(version)
    return _Range(range).matches(version)


def max_satisfying(versions, range):
    """Highest matching version string (as given), or None."""
    r = _Range(range)
    best = best_v = None
    for s in versions:
        try:
            v = Version.parse(s)
        except ValueError:
            continue
        if r.matches(v) and (best_v is None or v > best_v):
            best, best_v = s, v
    return best


def sort_versions(versions):
    """Versions sorted ascending by precedence (stable)."""
    return sorted(versions, key=Version.parse)
