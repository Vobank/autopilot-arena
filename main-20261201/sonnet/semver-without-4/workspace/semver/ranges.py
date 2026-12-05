"""Range parsing and matching, plus helpers built on top of it."""
import operator
import re
from collections import namedtuple

from .version import Version

# explicit: the comparator carries a prerelease the user wrote (not a generated bound).
_Comparator = namedtuple("_Comparator", "op version explicit")

_OPS = {"<": operator.lt, "<=": operator.le, ">": operator.gt,
        ">=": operator.ge, "=": operator.eq}
_OPERATORS = ("<=", ">=", "<", ">", "=", "^", "~")  # longest first
_WILDCARDS = ("x", "X", "*")
_NUM_RE = re.compile(r"0|[1-9][0-9]*", re.ASCII)

# Lowest possible version: nothing is below it, so "< 0.0.0-0" matches nothing.
_LOWEST = Version(0, 0, 0, (0,))
_NEVER = _Comparator("<", _LOWEST, False)


def _lower(major, minor, patch):
    """Lowest version (including prereleases) of major.minor.patch."""
    return Version(major, minor, patch, (0,))


def _parse_partial(text):
    """Return (parts, full_version).

    parts holds the leading numeric components (wildcards dropped); full_version
    is a Version when the text is a complete version (which may carry a
    prerelease/build), otherwise None.
    """
    try:
        v = Version.parse(text)
    except ValueError:
        pass
    else:
        return [v.major, v.minor, v.patch], v
    pieces = text.split(".")
    if len(pieces) > 3:
        raise ValueError(f"invalid version in range: {text!r}")
    parts = []
    wild = False
    for p in pieces:
        if p in _WILDCARDS:
            wild = True
        elif wild or not _NUM_RE.fullmatch(p):
            raise ValueError(f"invalid version in range: {text!r}")
        else:
            parts.append(int(p))
    full = Version(*parts) if len(parts) == 3 else None
    return parts, full


def _next_bound(parts):
    """Exclusive upper bound (...-0) of a 1- or 2-part partial version."""
    if len(parts) == 1:
        return _lower(parts[0] + 1, 0, 0)
    return _lower(parts[0], parts[1] + 1, 0)


def _fill(parts):
    return tuple(parts) + (0,) * (3 - len(parts))


def _partial_comparators(op, parts, full):
    if full is not None:
        return [_Comparator("=" if op == "" else op, full, bool(full.prerelease))]
    if not parts:  # wildcard only
        return [_NEVER] if op in ("<", ">") else []
    low = _fill(parts)
    if op in ("", "="):
        return [_Comparator(">=", Version(*low), False),
                _Comparator("<", _next_bound(parts), False)]
    if op == ">=":
        return [_Comparator(">=", Version(*low), False)]
    if op == ">":
        nxt = _next_bound(parts)
        return [_Comparator(">=", Version(nxt.major, nxt.minor, nxt.patch), False)]
    if op == "<":
        return [_Comparator("<", _lower(*low), False)]
    return [_Comparator("<", _next_bound(parts), False)]  # "<="


def _caret_tilde(op, text):
    _, full = _parse_partial(text)
    if full is None:
        raise ValueError(f"{op} requires a full version: {text!r}")
    if op == "~":
        upper = _lower(full.major, full.minor + 1, 0)
    elif full.major > 0:
        upper = _lower(full.major + 1, 0, 0)
    elif full.minor > 0:
        upper = _lower(0, full.minor + 1, 0)
    else:
        upper = _lower(0, 0, full.patch + 1)
    return [_Comparator(">=", full, bool(full.prerelease)), _Comparator("<", upper, False)]


def _parse_comparator(token):
    op = next((o for o in _OPERATORS if token.startswith(o)), "")
    text = token[len(op):]
    if op in ("^", "~"):
        return _caret_tilde(op, text)
    parts, full = _parse_partial(text)
    return _partial_comparators(op, parts, full)


def _parse_hyphen(low_text, high_text):
    low_parts, low_full = _parse_partial(low_text)
    high_parts, high_full = _parse_partial(high_text)
    comps = []
    if low_full is not None:
        comps.append(_Comparator(">=", low_full, bool(low_full.prerelease)))
    elif low_parts:
        comps.append(_Comparator(">=", Version(*_fill(low_parts)), False))
    if high_full is not None:
        comps.append(_Comparator("<=", high_full, bool(high_full.prerelease)))
    elif high_parts:
        comps.append(_Comparator("<", _next_bound(high_parts), False))
    return comps


def _parse_set(text):
    tokens = text.split()
    if "-" in tokens:
        if len(tokens) != 3 or tokens[1] != "-":
            raise ValueError(f"invalid hyphen range: {text!r}")
        return _parse_hyphen(tokens[0], tokens[2])
    comps = []
    for token in tokens:
        comps.extend(_parse_comparator(token))
    return comps


def _parse_range(range_text):
    if not isinstance(range_text, str):
        raise ValueError(f"range must be a string: {range_text!r}")
    return [_parse_set(s) for s in range_text.split("||")]


def _set_matches(version, comps):
    if not all(_OPS[c.op](version, c.version) for c in comps):
        return False
    if version.prerelease:
        triple = (version.major, version.minor, version.patch)
        return any(c.explicit and (c.version.major, c.version.minor, c.version.patch) == triple
                   for c in comps)
    return True


def satisfies(version, range):
    """True if version (Version or str) satisfies the range; ValueError if invalid."""
    v = version if isinstance(version, Version) else Version.parse(version)
    return any(_set_matches(v, comps) for comps in _parse_range(range))


def max_satisfying(versions, range):
    """Highest matching version string (as given), or None. Invalid strings are skipped."""
    sets = _parse_range(range)
    best, best_v = None, None
    for s in versions:
        try:
            v = Version.parse(s)
        except ValueError:
            continue
        if best_v is not None and not v > best_v:
            continue
        if any(_set_matches(v, comps) for comps in sets):
            best, best_v = s, v
    return best


def sort_versions(versions):
    """Versions sorted ascending by precedence (stable); ValueError on invalid."""
    parsed = [(Version.parse(s), s) for s in versions]
    parsed.sort(key=lambda p: p[0])
    return [s for _, s in parsed]
