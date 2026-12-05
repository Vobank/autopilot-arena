"""Semantic version parsing and precedence."""
import re

_NUM = r"(0|[1-9][0-9]*)"
_PRE_ID = r"(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
_BUILD_ID = r"[0-9A-Za-z-]+"
_VERSION_RE = re.compile(
    rf"{_NUM}\.{_NUM}\.{_NUM}"
    rf"(?:-({_PRE_ID}(?:\.{_PRE_ID})*))?"
    rf"(?:\+({_BUILD_ID}(?:\.{_BUILD_ID})*))?"
)


class Version:
    """An immutable semantic version. Ordering and equality ignore build."""

    __slots__ = ("major", "minor", "patch", "prerelease", "build")

    def __init__(self, major, minor, patch, prerelease=(), build=()):
        self.major = major
        self.minor = minor
        self.patch = patch
        self.prerelease = tuple(prerelease)
        self.build = tuple(build)

    @classmethod
    def parse(cls, text):
        m = _VERSION_RE.fullmatch(text) if isinstance(text, str) else None
        if m is None:
            raise ValueError(f"invalid version: {text!r}")
        major, minor, patch, pre, build = m.groups()
        prerelease = tuple(int(i) if i.isdigit() else i
                           for i in pre.split(".")) if pre else ()
        return cls(int(major), int(minor), int(patch), prerelease,
                   tuple(build.split(".")) if build else ())

    def _key(self):
        # A release sorts above any prerelease of the same triple.
        pre = tuple((0, i) if isinstance(i, int) else (1, i)
                    for i in self.prerelease)
        return (self.major, self.minor, self.patch,
                0 if self.prerelease else 1, pre)

    def __str__(self):
        s = f"{self.major}.{self.minor}.{self.patch}"
        if self.prerelease:
            s += "-" + ".".join(map(str, self.prerelease))
        if self.build:
            s += "+" + ".".join(self.build)
        return s

    def __repr__(self):
        return f"Version.parse({str(self)!r})"

    def __hash__(self):
        return hash(self._key())

    def _cmp(self, other, op):
        if not isinstance(other, Version):
            return NotImplemented
        return op(self._key(), other._key())

    def __eq__(self, other):
        return self._cmp(other, tuple.__eq__)

    def __lt__(self, other):
        return self._cmp(other, tuple.__lt__)

    def __le__(self, other):
        return self._cmp(other, tuple.__le__)

    def __gt__(self, other):
        return self._cmp(other, tuple.__gt__)

    def __ge__(self, other):
        return self._cmp(other, tuple.__ge__)
