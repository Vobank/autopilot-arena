"""SemVer 2.0 version parsing and precedence."""
import re

_IDENT = r"[0-9A-Za-z-]+"
_NUM = r"(0|[1-9][0-9]*)"
_VERSION_RE = re.compile(
    rf"{_NUM}\.{_NUM}\.{_NUM}(?:-({_IDENT}(?:\.{_IDENT})*))?(?:\+({_IDENT}(?:\.{_IDENT})*))?",
    re.ASCII,
)
_DIGITS_RE = re.compile(r"[0-9]+", re.ASCII)


def _parse_prerelease_id(ident):
    if _DIGITS_RE.fullmatch(ident):
        if len(ident) > 1 and ident[0] == "0":
            raise ValueError(f"leading zero in prerelease identifier: {ident!r}")
        return int(ident)
    return ident


class Version:
    __slots__ = ("major", "minor", "patch", "prerelease", "build", "_key")

    def __init__(self, major, minor, patch, prerelease=(), build=()):
        self.major = major
        self.minor = minor
        self.patch = patch
        self.prerelease = tuple(prerelease)
        self.build = tuple(build)
        # Numeric identifiers sort below textual ones; no prerelease sorts last.
        pre = tuple((0, i, "") if isinstance(i, int) else (1, 0, i) for i in self.prerelease)
        self._key = (major, minor, patch, 0 if self.prerelease else 1, pre)

    @classmethod
    def parse(cls, s):
        if not isinstance(s, str):
            raise ValueError(f"version must be a string: {s!r}")
        m = _VERSION_RE.fullmatch(s)
        if not m:
            raise ValueError(f"invalid version: {s!r}")
        major, minor, patch, pre, build = m.groups()
        prerelease = tuple(_parse_prerelease_id(i) for i in pre.split(".")) if pre else ()
        return cls(int(major), int(minor), int(patch), prerelease,
                   tuple(build.split(".")) if build else ())

    def __str__(self):
        s = f"{self.major}.{self.minor}.{self.patch}"
        if self.prerelease:
            s += "-" + ".".join(str(i) for i in self.prerelease)
        if self.build:
            s += "+" + ".".join(self.build)
        return s

    def __repr__(self):
        return f"Version({str(self)!r})"

    def __hash__(self):
        return hash(self._key)

    def __eq__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._key == other._key

    def __lt__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._key < other._key

    def __le__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._key <= other._key

    def __gt__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._key > other._key

    def __ge__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._key >= other._key
