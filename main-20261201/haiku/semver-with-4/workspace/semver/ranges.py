"""Range matching: comparators, caret/tilde/hyphen forms and the prerelease rule."""

from __future__ import annotations

import operator
import re

from .version import Version

_WILDCARDS = frozenset({"*", "x", "X"})
_NUMBER_RE = re.compile(r"0|[1-9][0-9]*")
_TOKEN_RE = re.compile(r"[^ \t\n\r\f\v]+")
_OPERATORS = {
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
    "=": operator.eq,
}
# Longest first, so "<=" is not read as "<" followed by "=".
_OPERATOR_PREFIXES = ("<=", ">=", "<", ">", "=")


class _Comparator:
    """One comparator: a list of (operator, Version) tests, or a comparator that matches nothing.

    ``written`` holds the full versions the user typed (for the prerelease rule).
    """

    __slots__ = ("tests", "never", "written")

    def __init__(self, tests=(), *, never=False, written=()):
        self.tests = tuple(tests)
        self.never = never
        self.written = tuple(written)

    @property
    def matches_all(self) -> bool:
        return not self.never and not self.tests

    def matches(self, version: Version) -> bool:
        if self.never:
            return False
        return all(_OPERATORS[op](version, bound) for op, bound in self.tests)


class _Set:
    """One AND-ed comparator set. An empty set matches any version."""

    __slots__ = ("comparators", "allowed_cores")

    def __init__(self, comparators):
        self.comparators = tuple(comparators)
        # Prerelease rule: a prerelease version needs a user-written prerelease with the same core.
        self.allowed_cores = frozenset(
            (w.major, w.minor, w.patch)
            for c in self.comparators
            for w in c.written
            if w.prerelease
        )

    def matches(self, version: Version) -> bool:
        if not self.comparators:
            return True
        if version.prerelease and (version.major, version.minor, version.patch) not in self.allowed_cores:
            return False
        return all(c.matches(version) for c in self.comparators)


_ANY_SET = _Set(())


def _parse_parts(text: str, original: str):
    """Split a version text into (major, minor, patch) with None for wildcards or missing parts.

    Returns (parts, full_version_or_None). A full version is returned parsed with its prerelease.
    """
    if "+" in text or "-" in text:
        full = Version.parse(text)  # raises for partial versions with a prerelease or build
        return (full.major, full.minor, full.patch), full
    pieces = text.split(".")
    if len(pieces) > 3:
        raise ValueError(f"invalid comparator version {original!r}")
    parts: list[int | None] = []
    seen_wildcard = False
    for piece in pieces:
        if piece in _WILDCARDS:
            seen_wildcard = True
            parts.append(None)
        elif seen_wildcard:
            raise ValueError(f"number after wildcard in {original!r}")
        elif _NUMBER_RE.fullmatch(piece):
            parts.append(int(piece))
        else:
            raise ValueError(f"invalid comparator version {original!r}")
    parts.extend([None] * (3 - len(parts)))
    if None not in parts:
        return tuple(parts), Version(*parts)
    return tuple(parts), None


def _bump(parts) -> Version:
    """The first version past a partial version, as a prerelease bound ``X-0``."""
    major, minor, patch = parts
    if minor is None:
        return Version(major + 1, 0, 0, ("0",))
    return Version(major, minor + 1, 0, ("0",))


def _lower(parts) -> Version:
    major, minor, patch = parts
    return Version(major, minor or 0, patch or 0)


def _comparator(token: str) -> _Comparator:
    op = next((p for p in _OPERATOR_PREFIXES if token.startswith(p)), "")
    text = token[len(op):]
    parts, full = _parse_parts(text, token)
    if parts[0] is None:  # "*", "x", "x.x", "*.*.*": any version
        if op in ("", "=", ">=", "<="):
            return _Comparator()
        return _Comparator(never=True)  # "<*" and ">*"
    if full is not None:
        test_op = op or "="
        return _Comparator([(test_op, full)], written=[full])
    lower = _lower(parts)
    upper = _bump(parts)  # the first version past this partial one, as an X-0 bound
    if op in ("", "="):
        return _Comparator([(">=", lower), ("<", upper)])
    if op == ">":
        return _Comparator([(">=", _next_release(parts))])
    if op == ">=":
        return _Comparator([(">=", lower)])
    if op == "<":
        return _Comparator([("<", Version(lower.major, lower.minor, lower.patch, ("0",)))])
    return _Comparator([("<", upper)])  # "<="


def _next_release(parts) -> Version:
    major, minor, _ = parts
    if minor is None:
        return Version(major + 1, 0, 0)
    return Version(major, minor + 1, 0)


def _caret_or_tilde(token: str, caret: bool) -> _Comparator:
    text = token[1:]
    parts, full = _parse_parts(text, token)
    if full is None:
        raise ValueError(f"{token!r} needs a full version")
    major, minor, patch = parts
    if caret:
        if major > 0:
            upper = Version(major + 1, 0, 0, ("0",))
        elif minor > 0:
            upper = Version(0, minor + 1, 0, ("0",))
        else:
            upper = Version(0, 0, patch + 1, ("0",))
    else:
        upper = Version(major, minor + 1, 0, ("0",))
    return _Comparator([(">=", full), ("<", upper)], written=[full])


def _hyphen_set(low_text: str, high_text: str, token: str) -> _Set:
    comparators = []
    low_parts, low_full = _parse_parts(low_text, token) if low_text not in _WILDCARDS else (None, None)
    if low_parts is not None and low_parts[0] is not None:
        if low_full is not None:
            comparators.append(_Comparator([(">=", low_full)], written=[low_full]))
        else:
            comparators.append(_Comparator([(">=", _lower(low_parts))]))
    high_parts, high_full = _parse_parts(high_text, token) if high_text not in _WILDCARDS else (None, None)
    if high_parts is not None and high_parts[0] is not None:
        if high_full is not None:
            comparators.append(_Comparator([("<=", high_full)], written=[high_full]))
        else:
            comparators.append(_Comparator([("<", _bump(high_parts))]))
    return _Set(comparators)


def _compile_set(text: str) -> _Set:
    tokens = _TOKEN_RE.findall(text)  # ASCII whitespace only
    if not tokens:
        return _ANY_SET
    if len(tokens) == 3 and tokens[1] == "-":
        return _hyphen_set(tokens[0], tokens[2], text.strip())
    comparators = []
    for token in tokens:
        if token.startswith("^"):
            comparators.append(_caret_or_tilde(token, caret=True))
        elif token.startswith("~"):
            comparators.append(_caret_or_tilde(token, caret=False))
        else:
            comparators.append(_comparator(token))
    return _Set(comparators)


def _compile_range(text: str) -> tuple[_Set, ...]:
    if not isinstance(text, str):
        raise ValueError(f"range must be a string, not {type(text).__name__}")
    return tuple(_compile_set(part) for part in text.split("||"))


def _as_version(version) -> Version:
    if isinstance(version, Version):
        return version
    return Version.parse(version)


def satisfies(version, range_: str) -> bool:
    """Return True if ``version`` (a Version or string) matches the range."""
    parsed = _as_version(version)
    return any(s.matches(parsed) for s in _compile_range(range_))


def max_satisfying(versions, range_: str):
    """Return the highest of ``versions`` matching the range, as given, or None.

    Strings that are not valid versions are skipped.
    """
    sets = _compile_range(range_)
    best_item = None
    best_version = None
    for item in versions:
        try:
            candidate = _as_version(item)
        except ValueError:
            continue
        if not any(s.matches(candidate) for s in sets):
            continue
        if best_version is None or candidate > best_version:
            best_item, best_version = item, candidate
    return best_item
