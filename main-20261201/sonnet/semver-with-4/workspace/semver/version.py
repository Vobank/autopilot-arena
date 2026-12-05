"""The Version type: parsing, formatting and SemVer 2.0 precedence."""

import re

_NUM = r"0|[1-9][0-9]*"
_PRE_ID = r"0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*"
_BUILD_ID = r"[0-9A-Za-z-]+"
_VERSION_RE = re.compile(
    rf"({_NUM})\.({_NUM})\.({_NUM})"
    rf"(?:-((?:{_PRE_ID})(?:\.(?:{_PRE_ID}))*))?"
    rf"(?:\+({_BUILD_ID}(?:\.{_BUILD_ID})*))?",
    re.ASCII,
)


def _pre_identifier(text):
    return int(text) if text.isdigit() else text


class Version:
    """An immutable semantic version. Build metadata is ignored by ordering."""

    __slots__ = ("major", "minor", "patch", "prerelease", "build", "_key")

    def __init__(self, major, minor, patch, prerelease=(), build=()):
        object.__setattr__(self, "major", major)
        object.__setattr__(self, "minor", minor)
        object.__setattr__(self, "patch", patch)
        object.__setattr__(self, "prerelease", tuple(prerelease))
        object.__setattr__(self, "build", tuple(build))
        # A release sorts after any of its prereleases (1 > 0); identifiers are
        # tagged so numeric ones sort below alphanumeric ones.
        pre = tuple(
            (0, i) if isinstance(i, int) else (1, i) for i in self.prerelease
        )
        object.__setattr__(
            self, "_key", (major, minor, patch, 0 if pre else 1, pre)
        )

    def __setattr__(self, name, value):
        raise AttributeError("Version is immutable")

    @classmethod
    def parse(cls, text):
        """Parse ``text``; raise ValueError if it is not a valid version."""
        if not isinstance(text, str):
            raise ValueError(f"version must be a string, got {type(text).__name__}")
        m = _VERSION_RE.fullmatch(text)
        if m is None:
            raise ValueError(f"invalid version: {text!r}")
        major, minor, patch, pre, build = m.groups()
        return cls(
            int(major), int(minor), int(patch),
            [_pre_identifier(i) for i in pre.split(".")] if pre else (),
            build.split(".") if build else (),
        )

    def __reduce__(self):
        return (Version, (self.major, self.minor, self.patch,
                          self.prerelease, self.build))

    def __str__(self):
        text = f"{self.major}.{self.minor}.{self.patch}"
        if self.prerelease:
            text += "-" + ".".join(str(i) for i in self.prerelease)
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
