"""Range parsing and matching helpers."""
import re

from .version import Version

_OPS = {
    "<": lambda a, b: a < b,
    "<=": lambda a, b: a <= b,
    ">": lambda a, b: a > b,
    ">=": lambda a, b: a >= b,
    "=": lambda a, b: a == b,
}
_COMPARATOR_RE = re.compile(r"(<=|>=|<|>|=)?(.+)", re.DOTALL)
_PARTIAL_RE = re.compile(
    r"(0|[1-9][0-9]*|[xX*])(?:\.(0|[1-9][0-9]*|[xX*])"
    r"(?:\.(0|[1-9][0-9]*|[xX*]))?)?"
)
_NOTHING = Version(0, 0, 0, (0,))  # lowest possible version, so "< it" is empty


class _Comparator:
    __slots__ = ("op", "version", "written")

    def __init__(self, op, version, written=False):
        self.op = op
        self.version = version
        # True when the user wrote this version (it may carry a prerelease tag
        # that unlocks prerelease matching), False for generated bounds.
        self.written = written

    def matches(self, v):
        return _OPS[self.op](v, self.version)


def _lower(nums):
    return Version(*(nums + [0] * (3 - len(nums))))


def _upper(nums):
    """Exclusive bound just past a partial version with 1 or 2 numbers."""
    if len(nums) == 1:
        return Version(nums[0] + 1, 0, 0, (0,))
    return Version(nums[0], nums[1] + 1, 0, (0,))


def _parse_partial(text):
    """Return ('full', Version) or ('partial', [numbers before any wildcard])."""
    m = _PARTIAL_RE.fullmatch(text)
    if m is None:
        return "full", Version.parse(text)
    nums, wild = [], False
    for part in m.groups():
        if part is None:
            continue
        if part in ("x", "X", "*"):
            wild = True
        elif wild:
            raise ValueError(f"number after wildcard: {text!r}")
        else:
            nums.append(int(part))
    if len(nums) == 3:
        return "full", Version(*nums)
    return "partial", nums


def _partial_comparators(op, nums):
    if not nums:
        if op in ("<", ">"):
            return [_Comparator("<", _NOTHING)]
        return []
    lo, hi = _lower(nums), _upper(nums)
    if op in ("", "="):
        return [_Comparator(">=", lo), _Comparator("<", hi)]
    if op == ">=":
        return [_Comparator(">=", lo)]
    if op == ">":
        return [_Comparator(">=", Version(hi.major, hi.minor, hi.patch))]
    if op == "<":
        return [_Comparator("<", Version(lo.major, lo.minor, lo.patch, (0,)))]
    return [_Comparator("<", hi)]  # "<="


def _full_version(text):
    kind, val = _parse_partial(text)
    if kind != "full":
        raise ValueError(f"full version required: {text!r}")
    return val


def _parse_comparator(token):
    if token[0] in "^~":
        v = _full_version(token[1:])
        if token[0] == "~":
            hi = Version(v.major, v.minor + 1, 0, (0,))
        elif v.major:
            hi = Version(v.major + 1, 0, 0, (0,))
        elif v.minor:
            hi = Version(0, v.minor + 1, 0, (0,))
        else:
            hi = Version(0, 0, v.patch + 1, (0,))
        return [_Comparator(">=", v, True), _Comparator("<", hi)]
    m = _COMPARATOR_RE.fullmatch(token)
    op, text = m.group(1) or "", m.group(2)
    kind, val = _parse_partial(text)
    if kind == "partial":
        return _partial_comparators(op, val)
    return [_Comparator(op or "=", val, True)]


def _parse_hyphen(low, high):
    comps = []
    kind, val = _parse_partial(low)
    if kind == "full":
        comps.append(_Comparator(">=", val, True))
    elif val:
        comps.append(_Comparator(">=", _lower(val)))
    kind, val = _parse_partial(high)
    if kind == "full":
        comps.append(_Comparator("<=", val, True))
    elif val:
        comps.append(_Comparator("<", _upper(val)))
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


def parse_range(text):
    if not isinstance(text, str):
        raise ValueError(f"range must be a string: {text!r}")
    return [_parse_set(part) for part in text.split("||")]


def _set_matches(comps, v):
    if not all(c.matches(v) for c in comps):
        return False
    if not v.prerelease:
        return True
    return any(c.written and c.version.prerelease
               and (c.version.major, c.version.minor, c.version.patch)
               == (v.major, v.minor, v.patch) for c in comps)


def range_matches(parsed, v):
    return any(_set_matches(comps, v) for comps in parsed)
