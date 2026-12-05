"""Range parsing and matching (``||`` sets, partials, ``^``, ``~``, hyphens)."""

import re
from functools import lru_cache

from .version import Version

_NUM = r"0|[1-9][0-9]*"
_PARTIAL_RE = re.compile(
    rf"(?P<a>{_NUM}|[xX*])(?:\.(?P<b>{_NUM}|[xX*])(?:\.(?P<c>{_NUM}|[xX*]))?)?"
)
_OPS = (">=", "<=", ">", "<", "=", "^", "~")
_NEVER = "never"  # pseudo-operator for a comparator nothing satisfies


def _zero_pre(major, minor, patch):
    """The lowest prerelease of a triple, used as an exclusive upper bound."""
    return Version(major, minor, patch, (0,))


def _fill(parts):
    """Pad leading numeric components with zeros up to a full triple."""
    return Version(*parts, *(0,) * (3 - len(parts)))


def _parse_partial(text):
    """Return ``(full_version_or_None, parts)``.

    ``parts`` holds the leading numeric components (wildcards and missing
    ones dropped); ``full_version`` is set only for a complete version.
    """
    if text and text[0] in "0123456789":
        try:
            full = Version.parse(text)
        except ValueError:
            pass
        else:
            return full, (full.major, full.minor, full.patch)
    m = _PARTIAL_RE.fullmatch(text)
    if m is None:
        raise ValueError(f"invalid version in range: {text!r}")
    parts = []
    wild = False
    for g in m.group("a", "b", "c"):
        if g is None:
            break
        if g in ("x", "X", "*"):
            wild = True
        elif wild:
            raise ValueError(f"number after wildcard in {text!r}")
        else:
            parts.append(int(g))
    return None, tuple(parts)


def _next(parts):
    """Exclusive bound just above everything matching a 1- or 2-part partial."""
    if len(parts) == 1:
        return _zero_pre(parts[0] + 1, 0, 0)
    return _zero_pre(parts[0], parts[1] + 1, 0)


def _lower(full, parts):
    """Comparators for ``>=`` a (possibly partial) version."""
    if full is not None:
        return [(">=", full)]
    return [(">=", _fill(parts))] if parts else []


def _upper_inclusive(full, parts):
    """Comparators for ``<=`` a (possibly partial) version."""
    if full is not None:
        return [("<=", full)]
    return [("<", _next(parts))] if parts else []


def _caret_tilde(op, full):
    major, minor, patch = full.major, full.minor, full.patch
    if op == "~":
        upper = _zero_pre(major, minor + 1, 0)
    elif major > 0:
        upper = _zero_pre(major + 1, 0, 0)
    elif minor > 0:
        upper = _zero_pre(0, minor + 1, 0)
    else:
        upper = _zero_pre(0, 0, patch + 1)
    return [(">=", full), ("<", upper)]


def _comparators(op, text):
    """Expand one operator+version into primitive ``(op, Version)`` pairs."""
    full, parts = _parse_partial(text)
    if op in ("^", "~"):
        if full is None:
            raise ValueError(f"{op} requires a full version: {text!r}")
        return _caret_tilde(op, full)
    if op in ("", "="):
        if full is not None:
            return [("=", full)]
        return _lower(None, parts) + ([("<", _next(parts))] if parts else [])
    if op == ">=":
        return _lower(full, parts)
    if op == "<=":
        return _upper_inclusive(full, parts)
    if not parts:  # ">*" and "<*" match nothing
        return [(_NEVER, None)]
    if full is not None:
        return [(op, full)]
    if op == ">":
        return [(">=", _fill(parts[:-1] + (parts[-1] + 1,)))]
    return [("<", _zero_pre(*(parts + (0,) * (3 - len(parts)))))]


def _matches(version, op, bound):
    if op == _NEVER:
        return False
    if op == "=":
        return version == bound
    if op == "<":
        return version < bound
    if op == "<=":
        return version <= bound
    if op == ">":
        return version > bound
    return version >= bound


class _ComparatorSet:
    """AND of comparators plus the prerelease anchors the user wrote."""

    __slots__ = ("comparators", "anchors")

    def __init__(self, tokens):
        self.comparators = []
        self.anchors = set()
        if len(tokens) == 3 and tokens[1] == "-":
            self._add(">=", tokens[0])
            self._add("<=", tokens[2])
            return
        for tok in tokens:
            op = next((o for o in _OPS if tok.startswith(o)), "")
            self._add(op, tok[len(op):])

    def _add(self, op, text):
        if not text:
            raise ValueError("operator without a version")
        full, parts = _parse_partial(text)
        if full is not None and full.prerelease:
            self.anchors.add(parts)
        self.comparators.extend(_comparators(op, text))

    def allows(self, version):
        if not all(_matches(version, op, b) for op, b in self.comparators):
            return False
        if version.prerelease:
            return (version.major, version.minor, version.patch) in self.anchors
        return True


@lru_cache(maxsize=256)
def _compile(range_text):
    if not isinstance(range_text, str):
        raise ValueError("range must be a string")
    sets = []
    for part in range_text.split("||"):
        tokens = part.split()
        if "-" in tokens and not (len(tokens) == 3 and tokens[1] == "-"):
            raise ValueError(f"invalid hyphen range: {part.strip()!r}")
        sets.append(_ComparatorSet(tokens))
    return tuple(sets)


def _allows_any(sets, version):
    return any(s.allows(version) for s in sets)


def satisfies(version, range):
    """True if ``version`` (a ``Version`` or string) matches ``range``."""
    if not isinstance(version, Version):
        version = Version.parse(version)
    return _allows_any(_compile(range), version)


def max_satisfying(versions, range):
    """Highest of ``versions`` matching ``range`` (as given), or ``None``.

    Invalid version strings are skipped; an invalid range raises ``ValueError``.
    """
    sets = _compile(range)
    best, best_text = None, None
    for text in versions:
        try:
            v = Version.parse(text)
        except ValueError:
            continue
        if (best is None or v > best) and _allows_any(sets, v):
            best, best_text = v, text
    return best_text


def sort_versions(versions):
    """Strings sorted ascending by precedence (stable); ``ValueError`` if invalid."""
    parsed = [(Version.parse(t), t) for t in versions]
    parsed.sort(key=lambda p: p[0])
    return [t for _, t in parsed]
