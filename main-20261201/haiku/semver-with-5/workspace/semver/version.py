"""The Version type: strict parsing, canonical text and SemVer 2.0 precedence."""

import re
from functools import total_ordering

_NUMERIC = r"0|[1-9][0-9]*"
_PRERELEASE_ID = r"(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
_BUILD_ID = r"[0-9A-Za-z-]+"
_VERSION_RE = re.compile(
    rf"({_NUMERIC})\.({_NUMERIC})\.({_NUMERIC})"
    rf"(?:-({_PRERELEASE_ID}(?:\.{_PRERELEASE_ID})*))?"
    rf"(?:\+({_BUILD_ID}(?:\.{_BUILD_ID})*))?"
)


_PRERELEASE_PART_RE = re.compile(_PRERELEASE_ID)
_BUILD_PART_RE = re.compile(_BUILD_ID)


def _identifier(text):
    return int(text) if text.isdigit() else text


def _prerelease_identifier(part):
    """Normalise one prerelease identifier: all-digit text becomes int, anything else must be valid."""
    if type(part) is int:
        if part < 0:
            raise ValueError(f"numeric prerelease identifier must be >= 0: {part!r}")
        return part
    if type(part) is not str or not _PRERELEASE_PART_RE.fullmatch(part):
        raise ValueError(f"invalid prerelease identifier: {part!r}")
    return _identifier(part)


def _build_identifier(part):
    if type(part) is not str or not _BUILD_PART_RE.fullmatch(part):
        raise ValueError(f"invalid build identifier: {part!r}")
    return part


def _identifier_key(identifier):
    # Numeric identifiers sort below alphanumeric ones; each kind orders naturally.
    if isinstance(identifier, int):
        return (0, identifier, "")
    return (1, 0, identifier)


@total_ordering
class Version:
    """An immutable semantic version. BUILD metadata is kept but ignored by ordering and equality."""

    __slots__ = ("major", "minor", "patch", "prerelease", "build")

    def __init__(self, major, minor, patch, prerelease=(), build=()):
        for name, number in (("major", major), ("minor", minor), ("patch", patch)):
            if type(number) is not int or number < 0:
                raise ValueError(f"{name} must be a non-negative int: {number!r}")
        if isinstance(prerelease, str) or isinstance(build, str):
            raise ValueError("prerelease and build must be sequences of identifiers, not strings")
        values = (
            ("major", major),
            ("minor", minor),
            ("patch", patch),
            ("prerelease", tuple(_prerelease_identifier(part) for part in prerelease)),
            ("build", tuple(_build_identifier(part) for part in build)),
        )
        for name, value in values:
            object.__setattr__(self, name, value)

    def __setattr__(self, name, value):
        raise AttributeError("Version objects are immutable")

    def __delattr__(self, name):
        raise AttributeError("Version objects are immutable")

    def __reduce__(self):
        return (Version, (self.major, self.minor, self.patch, self.prerelease, self.build))

    @classmethod
    def parse(cls, text):
        """Parse MAJOR.MINOR.PATCH[-PRERELEASE][+BUILD]; raise ValueError on anything else."""
        match = _VERSION_RE.fullmatch(text) if isinstance(text, str) else None
        if match is None:
            raise ValueError(f"invalid semantic version: {text!r}")
        major, minor, patch, prerelease, build = match.groups()
        return cls(
            int(major),
            int(minor),
            int(patch),
            tuple(_identifier(part) for part in prerelease.split(".")) if prerelease else (),
            build.split(".") if build else (),
        )

    def _key(self):
        core = (self.major, self.minor, self.patch)
        if not self.prerelease:
            return (core, 1, ())  # a release ranks above every prerelease of the same core
        return (core, 0, tuple(_identifier_key(part) for part in self.prerelease))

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
        text = f"{self.major}.{self.minor}.{self.patch}"
        if self.prerelease:
            text += "-" + ".".join(str(part) for part in self.prerelease)
        if self.build:
            text += "+" + ".".join(self.build)
        return text

    def __repr__(self):
        return f"Version({str(self)!r})"
