"""The Version type: parsing, canonical text and SemVer 2.0 precedence."""

import re

_NUM = r"(0|[1-9][0-9]*)"
_PRE_ID = r"(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
_BUILD_ID = r"[0-9A-Za-z-]+"
_PRE_ID_RE = re.compile(_PRE_ID)
_BUILD_ID_RE = re.compile(_BUILD_ID)
_VERSION_RE =re.compile(
    rf"{_NUM}\.{_NUM}\.{_NUM}"
    rf"(?:-({_PRE_ID}(?:\.{_PRE_ID})*))?"
    rf"(?:\+({_BUILD_ID}(?:\.{_BUILD_ID})*))?"
)


class Version:
    """An immutable semantic version. Build metadata is ignored by ==, ordering and hash."""

    __slots__ = ("major", "minor", "patch", "prerelease", "build", "_key")

    def __init__(self, major, minor, patch, prerelease=(), build=()):
        for n in (major, minor, patch):
            if type(n) is not int or n < 0:
                raise ValueError(f"version numbers must be non-negative ints: {n!r}")
        for ident in prerelease:
            if type(ident) is int:
                if ident < 0:
                    raise ValueError(f"invalid prerelease identifier: {ident!r}")
            elif not (isinstance(ident, str) and _PRE_ID_RE.fullmatch(ident) and not ident.isdigit()):
                raise ValueError(f"invalid prerelease identifier: {ident!r}")
        for ident in build:
            if not (isinstance(ident, str) and _BUILD_ID_RE.fullmatch(ident)):
                raise ValueError(f"invalid build identifier: {ident!r}")
        set_ = object.__setattr__
        set_(self, "major", major)
        set_(self, "minor", minor)
        set_(self, "patch", patch)
        set_(self, "prerelease", tuple(prerelease))
        set_(self, "build", tuple(build))
        # Numeric identifiers sort below textual ones; no prerelease sorts above any prerelease.
        pre_key = tuple((0, i, "") if isinstance(i, int) else (1, 0, i) for i in self.prerelease)
        set_(self, "_key", (major, minor, patch, 0 if self.prerelease else 1, pre_key))

    @property
    def release(self):
        """The (major, minor, patch) triple."""
        return (self.major, self.minor, self.patch)

    def __setattr__(self, name, value):
        raise AttributeError("Version is immutable")

    def __delattr__(self, name):
        raise AttributeError("Version is immutable")

    @classmethod
    def parse(cls, text):
        """Parse a full version string; raise ValueError if it is not valid."""
        if not isinstance(text, str):
            raise ValueError(f"version must be a string, got {type(text).__name__}")
        m = _VERSION_RE.fullmatch(text)
        if m is None:
            raise ValueError(f"invalid version: {text!r}")
        major, minor, patch, pre, build = m.groups()
        prerelease = tuple(int(i) if i.isdigit() else i for i in pre.split(".")) if pre else ()
        return cls(int(major), int(minor), int(patch), prerelease, build.split(".") if build else ())

    def __str__(self):
        text = f"{self.major}.{self.minor}.{self.patch}"
        if self.prerelease:
            text += "-" + ".".join(map(str, self.prerelease))
        if self.build:
            text += "+" + ".".join(self.build)
        return text

    def __repr__(self):
        return f"Version.parse({str(self)!r})"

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
