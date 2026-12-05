"""The ``Version`` type: parsing, formatting and SemVer 2.0 precedence."""

import re

_NUM = r"(0|[1-9][0-9]*)"
_PRE_ID = r"(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
_BUILD_ID = r"[0-9A-Za-z-]+"
_VERSION_RE = re.compile(
    rf"{_NUM}\.{_NUM}\.{_NUM}"
    rf"(?:-({_PRE_ID}(?:\.{_PRE_ID})*))?"
    rf"(?:\+({_BUILD_ID}(?:\.{_BUILD_ID})*))?"
)


def _pre_identifier(text):
    return int(text) if text.isdigit() else text


class Version:
    """An immutable semantic version."""

    __slots__ = ("major", "minor", "patch", "prerelease", "build", "_key")

    def __init__(self, major, minor, patch, prerelease=(), build=()):
        object.__setattr__(self, "major", major)
        object.__setattr__(self, "minor", minor)
        object.__setattr__(self, "patch", patch)
        object.__setattr__(self, "prerelease", tuple(prerelease))
        object.__setattr__(self, "build", tuple(build))
        object.__setattr__(self, "_key", self._make_key())

    def __setattr__(self, name, value):
        raise AttributeError("Version is immutable")

    def __delattr__(self, name):
        raise AttributeError("Version is immutable")

    def __reduce__(self):
        # Needed for copy/pickle: slot restore would hit the immutability guard.
        return (Version, (self.major, self.minor, self.patch, self.prerelease, self.build))

    def _make_key(self):
        # Numeric identifiers sort below textual ones; a missing prerelease
        # sorts above any prerelease; a shorter identifier list is lower.
        pre = tuple(
            (0, i, "") if isinstance(i, int) else (1, 0, i)
            for i in self.prerelease
        )
        return (self.major, self.minor, self.patch, not self.prerelease, pre)

    @classmethod
    def parse(cls, text):
        """Parse ``text``; raise ``ValueError`` if it is not a valid version."""
        if not isinstance(text, str):
            raise ValueError(f"version must be a string, got {type(text).__name__}")
        m = _VERSION_RE.fullmatch(text)
        if m is None:
            raise ValueError(f"invalid version: {text!r}")
        major, minor, patch, pre, build = m.groups()
        return cls(
            int(major),
            int(minor),
            int(patch),
            [_pre_identifier(i) for i in pre.split(".")] if pre else (),
            build.split(".") if build else (),
        )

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
