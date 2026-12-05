"""Semantic version parsing and precedence."""

import re

_NUM = r"0|[1-9][0-9]*"
_PRE_ID = r"0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*"
_BUILD_ID = r"[0-9A-Za-z-]+"
_VERSION_RE = re.compile(
    rf"({_NUM})\.({_NUM})\.({_NUM})"
    rf"(?:-((?:{_PRE_ID})(?:\.(?:{_PRE_ID}))*))?"
    rf"(?:\+({_BUILD_ID}(?:\.{_BUILD_ID})*))?"
)


def _pre_ident(text):
    return int(text) if text.isdigit() else text


class Version:
    """An immutable semantic version. BUILD is ignored for ordering/equality."""

    __slots__ = ("major", "minor", "patch", "prerelease", "build", "_key")

    def __init__(self, major, minor, patch, prerelease=(), build=()):
        self.major = major
        self.minor = minor
        self.patch = patch
        self.prerelease = tuple(prerelease)
        self.build = tuple(build)
        if self.prerelease:
            # numeric identifiers sort below alphanumeric ones
            ids = tuple((0, i, "") if isinstance(i, int) else (1, 0, i)
                        for i in self.prerelease)
            pre = (0, ids)
        else:
            pre = (1, ())  # a release outranks any of its prereleases
        self._key = (major, minor, patch, pre)

    @classmethod
    def parse(cls, text):
        if not isinstance(text, str):
            raise ValueError(f"invalid version: {text!r}")
        m = _VERSION_RE.fullmatch(text)
        if m is None:
            raise ValueError(f"invalid version: {text!r}")
        major, minor, patch, pre, build = m.groups()
        return cls(
            int(major), int(minor), int(patch),
            [_pre_ident(i) for i in pre.split(".")] if pre else (),
            build.split(".") if build else (),
        )

    def __str__(self):
        out = f"{self.major}.{self.minor}.{self.patch}"
        if self.prerelease:
            out += "-" + ".".join(map(str, self.prerelease))
        if self.build:
            out += "+" + ".".join(self.build)
        return out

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
