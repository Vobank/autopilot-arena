"""Semantic versions (SemVer 2.0.0): parsing, precedence and ordering."""

import re

__all__ = ["Version", "sort_versions"]

_NUMERIC = r"0|[1-9][0-9]*"
_PRERELEASE_ID = r"0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*"
_BUILD_ID = r"[0-9A-Za-z-]+"

_VERSION_RE = re.compile(
    rf"(?P<major>{_NUMERIC})\.(?P<minor>{_NUMERIC})\.(?P<patch>{_NUMERIC})"
    rf"(?:-(?P<prerelease>(?:{_PRERELEASE_ID})(?:\.(?:{_PRERELEASE_ID}))*))?"
    rf"(?:\+(?P<build>{_BUILD_ID}(?:\.{_BUILD_ID})*))?"
)


def _prerelease_identifier(text):
    """Numeric identifiers become ints, all others stay strings."""
    return int(text) if text.isdigit() else text


def _identifier_key(identifier):
    """Sort key for one prerelease identifier: numeric ones sort below alphanumeric ones."""
    if isinstance(identifier, int):
        return (0, identifier, "")
    return (1, 0, identifier)


class Version:
    """An immutable semantic version.

    Use `Version.parse` to build one from text. Build metadata takes no part in
    ordering or equality, so `1.0.0+a == 1.0.0+b`.
    """

    __slots__ = ("_major", "_minor", "_patch", "_prerelease", "_build", "_key")

    def __init__(self, major, minor, patch, prerelease=(), build=()):
        self._major = major
        self._minor = minor
        self._patch = patch
        self._prerelease = tuple(prerelease)
        self._build = tuple(build)
        if self._prerelease:
            # A prerelease sorts below the release with the same core, so its
            # key carries 0 where a release carries 1 (and no identifiers).
            self._key = (major, minor, patch, 0,
                         tuple(_identifier_key(x) for x in self._prerelease))
        else:
            self._key = (major, minor, patch, 1, ())

    @classmethod
    def parse(cls, text):
        """Parse `MAJOR.MINOR.PATCH[-PRERELEASE][+BUILD]`; raise ValueError if invalid."""
        if not isinstance(text, str):
            raise ValueError(f"version must be a string, not {type(text).__name__}")
        match = _VERSION_RE.fullmatch(text)
        if match is None:
            raise ValueError(f"invalid version: {text!r}")
        prerelease = match.group("prerelease")
        build = match.group("build")
        return cls(
            int(match.group("major")),
            int(match.group("minor")),
            int(match.group("patch")),
            tuple(_prerelease_identifier(x) for x in prerelease.split(".")) if prerelease else (),
            tuple(build.split(".")) if build else (),
        )

    @property
    def major(self):
        return self._major

    @property
    def minor(self):
        return self._minor

    @property
    def patch(self):
        return self._patch

    @property
    def prerelease(self):
        return self._prerelease

    @property
    def build(self):
        return self._build

    @property
    def core(self):
        """The (major, minor, patch) triple."""
        return (self._major, self._minor, self._patch)

    def __str__(self):
        text = f"{self._major}.{self._minor}.{self._patch}"
        if self._prerelease:
            text += "-" + ".".join(str(x) for x in self._prerelease)
        if self._build:
            text += "+" + ".".join(self._build)
        return text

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


def sort_versions(versions):
    """Return the version strings sorted ascending by precedence.

    Strings of equal precedence (differing only in build metadata) keep their
    input order. Raises ValueError if any string is not a valid version.
    """
    keyed = [(Version.parse(text), text) for text in versions]
    keyed.sort(key=lambda pair: pair[0])
    return [text for _, text in keyed]
