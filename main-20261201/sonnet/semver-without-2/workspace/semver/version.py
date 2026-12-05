"""The Version class: parsing and SemVer 2.0 precedence."""
import re
from functools import total_ordering

_NUM = r"(0|[1-9][0-9]*)"
_PRE_ID = r"(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
_BUILD_ID = r"[0-9A-Za-z-]+"
_VERSION_RE = re.compile(
    rf"{_NUM}\.{_NUM}\.{_NUM}"
    rf"(?:-({_PRE_ID}(?:\.{_PRE_ID})*))?"
    rf"(?:\+({_BUILD_ID}(?:\.{_BUILD_ID})*))?"
)


@total_ordering
class Version:
    __slots__ = ("major", "minor", "patch", "prerelease", "build")

    def __init__(self, major, minor, patch, prerelease=(), build=()):
        self.major = major
        self.minor = minor
        self.patch = patch
        self.prerelease = tuple(prerelease)
        self.build = tuple(build)

    @classmethod
    def parse(cls, s):
        if not isinstance(s, str):
            raise ValueError(f"version must be a string: {s!r}")
        m = _VERSION_RE.fullmatch(s)
        if m is None:
            raise ValueError(f"invalid version: {s!r}")
        major, minor, patch, pre, build = m.groups()
        prerelease = tuple(
            int(p) if p.isdigit() else p for p in pre.split(".")
        ) if pre else ()
        return cls(int(major), int(minor), int(patch), prerelease,
                   tuple(build.split(".")) if build else ())

    def _key(self):
        # No prerelease sorts above any prerelease; numeric ids below text ids.
        pre = tuple((0, p, "") if isinstance(p, int) else (1, 0, p)
                    for p in self.prerelease)
        return (self.major, self.minor, self.patch,
                0 if self.prerelease else 1, pre)

    def __eq__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._key() == other._key()

    def __lt__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._key() < other._key()

    def __hash__(self):
        return hash(self._key())

    def __str__(self):
        s = f"{self.major}.{self.minor}.{self.patch}"
        if self.prerelease:
            s += "-" + ".".join(str(p) for p in self.prerelease)
        if self.build:
            s += "+" + ".".join(self.build)
        return s

    def __repr__(self):
        return f"Version({str(self)!r})"
