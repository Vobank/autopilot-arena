"""Range parsing and matching.

A parsed set is a list of comparators ``(op, bound, user)`` where ``user`` is
True for bounds written by the user with a prerelease (these are what allow
prerelease versions to match).
"""
import operator
import re

from .version import Version

_OPS = {
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
    "=": operator.eq,
}
_TOKEN_RE = re.compile(r"(<=|>=|<|>|=|\^|~)?(.*)", re.DOTALL)
_PART = r"(0|[1-9][0-9]*|[xX*])"
_PARTIAL_RE = re.compile(rf"{_PART}(?:\.{_PART})?(?:\.{_PART})?")
_WILDCARDS = "xX*"

# Nothing sorts below the lowest prerelease of 0.0.0.
_NOTHING = ("<", Version(0, 0, 0, (0,)), False)


def _ceil(major, minor=0, patch=0):
    """Exclusive upper bound: the lowest prerelease of the given triple."""
    return Version(major, minor, patch, (0,))


def _parse_partial(text):
    """Return (parts, full): parts are the leading numbers given (0-3);
    full is a Version when a complete version (maybe with prerelease/build)
    was given, else None."""
    m = _PARTIAL_RE.fullmatch(text)
    if m:
        raw = [g for g in m.groups() if g is not None]
        parts = []
        for i, p in enumerate(raw):
            if p in _WILDCARDS:
                if any(q not in _WILDCARDS for q in raw[i:]):
                    raise ValueError(f"invalid range version: {text!r}")
                break
            parts.append(int(p))
        if len(parts) == 3:
            return parts, Version(*parts)
        return parts, None
    try:
        v = Version.parse(text)
    except ValueError:
        raise ValueError(f"invalid range version: {text!r}") from None
    return [v.major, v.minor, v.patch], v


def _next_partial(parts):
    """Exclusive bound just past a 1- or 2-number partial."""
    if len(parts) == 1:
        return _ceil(parts[0] + 1)
    return _ceil(parts[0], parts[1] + 1)


def _padded(parts):
    return parts + [0] * (3 - len(parts))


def _primitive(op, parts, full):
    if full is not None:
        return [(op or "=", full, bool(full.prerelease))]
    if not parts:  # wildcard only
        return [_NOTHING] if op in ("<", ">") else []
    lower = Version(*_padded(parts))
    nxt = _next_partial(parts)
    if op in ("", "="):
        return [(">=", lower, False), ("<", nxt, False)]
    if op == ">=":
        return [(">=", lower, False)]
    if op == ">":
        return [(">=", Version(*nxt._key[:3]), False)]
    if op == "<":
        return [("<", _ceil(*_padded(parts)), False)]
    return [("<", nxt, False)]  # "<="


def _caret_tilde(op, text):
    v = Version.parse(text)  # ValueError unless a full version
    if op == "~":
        upper = _ceil(v.major, v.minor + 1)
    elif v.major > 0:
        upper = _ceil(v.major + 1)
    elif v.minor > 0:
        upper = _ceil(0, v.minor + 1)
    else:
        upper = _ceil(0, 0, v.patch + 1)
    return [(">=", v, bool(v.prerelease)), ("<", upper, False)]


def _hyphen(low_text, high_text):
    comps = []
    parts, full = _parse_partial(low_text)
    if full is not None:
        comps.append((">=", full, bool(full.prerelease)))
    elif parts:
        comps.append((">=", Version(*_padded(parts)), False))
    parts, full = _parse_partial(high_text)
    if full is not None:
        comps.append(("<=", full, bool(full.prerelease)))
    elif parts:
        comps.append(("<", _next_partial(parts), False))
    return comps


def _parse_set(text):
    tokens = text.split()
    if "-" in tokens:
        if len(tokens) != 3 or tokens[1] != "-":
            raise ValueError(f"invalid hyphen range: {text!r}")
        return _hyphen(tokens[0], tokens[2])
    comps = []
    for tok in tokens:
        op, rest = _TOKEN_RE.fullmatch(tok).groups()
        if op in ("^", "~"):
            comps.extend(_caret_tilde(op, rest))
        else:
            parts, full = _parse_partial(rest)
            comps.extend(_primitive(op or "", parts, full))
    return comps


def _parse_range(text):
    if not isinstance(text, str):
        raise ValueError(f"invalid range: {text!r}")
    return [_parse_set(s) for s in text.split("||")]


def _set_matches(comps, v):
    if not all(_OPS[op](v, bound) for op, bound, _ in comps):
        return False
    if v.prerelease:
        triple = (v.major, v.minor, v.patch)
        return any(user and (b.major, b.minor, b.patch) == triple for _, b, user in comps)
    return True


def _matches(sets, v):
    return any(_set_matches(comps, v) for comps in sets)


def satisfies(version, range):
    if not isinstance(version, Version):
        version = Version.parse(version)
    return _matches(_parse_range(range), version)


def max_satisfying(versions, range):
    sets = _parse_range(range)
    best, best_v = None, None
    for s in versions:
        try:
            v = Version.parse(s)
        except ValueError:
            continue
        if (best_v is None or v > best_v) and _matches(sets, v):
            best, best_v = s, v
    return best


def sort_versions(versions):
    return sorted(versions, key=Version.parse)
