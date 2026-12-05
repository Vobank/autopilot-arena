"""Range parsing and matching (npm-style comparator sets)."""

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
_OP_PREFIXES = ("<=", ">=", "<", ">", "=")
_WS_RE = re.compile(r"[ \t\r\n\f\v]+")  # ASCII whitespace only
_WILD = "xX*"
_PARTIAL_RE = re.compile(
    r"(?P<major>[0-9]+|[xX*])"
    r"(?:\.(?P<minor>[0-9]+|[xX*])"
    r"(?:\.(?P<patch>[0-9]+|[xX*])"
    r"(?:-(?P<pre>[0-9A-Za-z.-]+))?(?:\+(?P<build>[0-9A-Za-z.-]+))?)?)?"
)

# 0.0.0-0 is the lowest possible version, so "< 0.0.0-0" matches nothing.
_NOTHING = [("<", Version(0, 0, 0, (0,)))]


def _below(major, minor, patch):
    """The `-0` bound that sits under every prerelease of major.minor.patch."""
    return Version(major, minor, patch, (0,))


def _parse_partial(text):
    """Return (nums, full): the leading numeric parts (0-3 of them) and, when the
    text is a complete version, the parsed Version (else None)."""
    m = _PARTIAL_RE.fullmatch(text)
    if m is None:
        raise ValueError(f"invalid version in range: {text!r}")
    nums = []
    seen_wild = False
    for name in ("major", "minor", "patch"):
        part = m.group(name)
        if part is None:
            continue
        if part in _WILD:
            seen_wild = True
        elif seen_wild:
            raise ValueError(f"number after wildcard: {text!r}")
        else:
            nums.append(int(part))
    if any(len(p) > 1 and p[0] == "0" for p in m.group("major", "minor", "patch") if p):
        raise ValueError(f"leading zero: {text!r}")
    if len(nums) == 3:
        return nums, Version.parse(text)
    if m.group("pre") is not None or m.group("build") is not None:
        raise ValueError(f"prerelease/build needs a full version: {text!r}")
    return nums, None


def _floor(nums):
    return Version(*(nums + [0] * (3 - len(nums))))


def _next_floor(nums):
    """First version after everything matching the 1- or 2-number partial."""
    return Version(nums[0] + 1, 0, 0) if len(nums) == 1 else Version(nums[0], nums[1] + 1, 0)


def _comparators(op, nums, full):
    """Expand `op` applied to a (possibly partial) version into primitive comparators."""
    if full is not None:
        return [(op or "=", full)]
    if not nums:
        return [] if op in ("", "=", ">=", "<=") else list(_NOTHING)
    upper = _next_floor(nums)
    if op in ("", "="):
        return [(">=", _floor(nums)), ("<", _below(*upper.release))]
    if op == ">=":
        return [(">=", _floor(nums))]
    if op == ">":
        return [(">=", upper)]
    if op == "<":
        return [("<", _below(*_floor(nums).release))]
    return [("<", _below(*upper.release))]  # "<="


def _caret_tilde(sigil, text):
    nums, full = _parse_partial(text)
    if full is None:
        raise ValueError(f"{sigil} requires a full version: {text!r}")
    major, minor, patch = nums
    if sigil == "~":
        upper = _below(major, minor + 1, 0)
    elif major > 0:
        upper = _below(major + 1, 0, 0)
    elif minor > 0:
        upper = _below(0, minor + 1, 0)
    else:
        upper = _below(0, 0, patch + 1)
    return [(">=", Version(major, minor, patch, full.prerelease)), ("<", upper)], [full]


def _hyphen(a, b):
    a_nums, a_full = _parse_partial(a)
    b_nums, b_full = _parse_partial(b)
    comps = []
    if a_nums:
        comps.append((">=", a_full or _floor(a_nums)))
    if b_full is not None:
        comps.append(("<=", b_full))
    elif b_nums:
        comps.append(("<", _below(*_next_floor(b_nums).release)))
    return comps, [v for v in (a_full, b_full) if v is not None]


class _Set:
    """An AND-ed set of comparators plus the versions the user wrote (for the prerelease rule)."""

    def __init__(self, text):
        tokens = [t for t in _WS_RE.split(text) if t]
        self.comps = []
        self.written = []
        if "-" in tokens:
            if len(tokens) != 3 or tokens[1] != "-":
                raise ValueError(f"invalid hyphen range: {text!r}")
            self.comps, self.written = _hyphen(tokens[0], tokens[2])
            return
        for tok in tokens:
            if tok[0] in "^~":
                comps, written = _caret_tilde(tok[0], tok[1:])
            else:
                op = next((o for o in _OP_PREFIXES if tok.startswith(o)), "")
                nums, full = _parse_partial(tok[len(op):])
                comps, written = _comparators(op, nums, full), [full] if full else []
            self.comps += comps
            self.written += written

    def matches(self, version):
        if not all(_OPS[op](version, bound) for op, bound in self.comps):
            return False
        if not version.prerelease:
            return True
        return any(w.prerelease and w.release == version.release for w in self.written)


class Range:
    """A parsed range: a union of comparator sets."""

    def __init__(self, text):
        if not isinstance(text, str):
            raise ValueError(f"range must be a string, got {type(text).__name__}")
        self.sets = [_Set(part) for part in text.split("||")]

    def matches(self, version):
        return any(s.matches(version) for s in self.sets)
