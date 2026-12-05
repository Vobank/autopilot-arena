"""The Version type: parsing and SemVer 2.0 precedence."""
import re

_NUM = r"(0|[1-9][0-9]*)"
_PRE_ID = r"(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
_BUILD_ID = r"[0-9A-Za-z-]+"
_VERSION_RE = re.compile(
    rf"{_NUM}\.{_NUM}\.{_NUM}"
    rf"(?:-({_PRE_ID}(?:\.{_PRE_ID})*))?"
    rf"(?:\+({_BUILD_ID}(?:\.{_BUILD_ID})*))?"
)


_PRE_ID_RE = re.compile(_PRE_ID)
_BUILD_ID_RE = re.compile(_BUILD_ID)


def _identifier(text):
    return int(text) if text.isdigit() else text


class Version:
    """An immutable semantic version. Build metadata is ignored by ==, hash and ordering."""

    __slots__ = ("major", "minor", "patch", "prerelease", "build", "_key")

    def __init__(self, major, minor, patch, prerelease=(), build=()):
        prerelease = tuple(prerelease)
        build = tuple(build)
        for n in (major, minor, patch):
            if type(n) is not int or n < 0:
                raise ValueError(f"invalid version number: {n!r}")
        for i in prerelease:
            if not (type(i) is int and i >= 0 or type(i) is str and _PRE_ID_RE.fullmatch(i) and not i.isdigit()):
                raise ValueError(f"invalid prerelease identifier: {i!r}")
        for i in build:
            if type(i) is not str or not _BUILD_ID_RE.fullmatch(i):
                raise ValueError(f"invalid build identifier: {i!r}")
        _set = object.__setattr__
        _set(self, "major", major)
        _set(self, "minor", minor)
        _set(self, "patch", patch)
        _set(self, "prerelease", prerelease)
        _set(self, "build", build)
        # A release sorts after any of its prereleases; numeric ids sort before text ids.
        if self.prerelease:
            ids = tuple((0, i, "") if isinstance(i, int) else (1, 0, i) for i in self.prerelease)
            pre = (0, ids)
        else:
            pre = (1, ())
        _set(self, "_key", (major, minor, patch, pre))

    def __setattr__(self, name, value):
        raise AttributeError("Version is immutable")

    @classmethod
    def parse(cls, text):
        if not isinstance(text, str):
            raise ValueError(f"version must be a string, got {type(text).__name__}")
        m = _VERSION_RE.fullmatch(text)
        if m is None:
            raise ValueError(f"invalid version: {text!r}")
        major, minor, patch, pre, build = m.groups()
        return cls(
            int(major), int(minor), int(patch),
            [_identifier(i) for i in pre.split(".")] if pre else (),
            build.split(".") if build else (),
        )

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
        return self._key == other._key if isinstance(other, Version) else NotImplemented

    def __lt__(self, other):
        return self._key < other._key if isinstance(other, Version) else NotImplemented

    def __le__(self, other):
        return self._key <= other._key if isinstance(other, Version) else NotImplemented

    def __gt__(self, other):
        return self._key > other._key if isinstance(other, Version) else NotImplemented

    def __ge__(self, other):
        return self._key >= other._key if isinstance(other, Version) else NotImplemented
