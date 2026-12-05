"""SemVer 2.0.0 versions: parsing, precedence and sorting."""

import functools
import re

_IDENTIFIER = r"[0-9A-Za-z-]+"
_CORE = r"(0|[1-9][0-9]*)"
_VERSION_RE = re.compile(
    rf"{_CORE}\.{_CORE}\.{_CORE}"
    rf"(?:-({_IDENTIFIER}(?:\.{_IDENTIFIER})*))?"
    rf"(?:\+({_IDENTIFIER}(?:\.{_IDENTIFIER})*))?"
)


def _prerelease_identifier(identifier, text):
    if identifier.isdigit():
        if len(identifier) > 1 and identifier[0] == "0":
            raise ValueError(f"numeric prerelease identifier has a leading zero: {text!r}")
        return int(identifier)
    return identifier


def _precedence_key(major, minor, patch, prerelease):
    """Tuple whose ordering matches SemVer precedence (build metadata excluded)."""
    if prerelease:
        # Numeric identifiers sort below alphanumeric ones; a shorter list sorts
        # below a longer one with the same prefix, as tuple comparison does.
        identifiers = tuple((0, p) if isinstance(p, int) else (1, p) for p in prerelease)
        prerelease_key = (0, identifiers)
    else:
        # A release sorts above any prerelease of the same MAJOR.MINOR.PATCH.
        prerelease_key = (1, ())
    return (major, minor, patch, prerelease_key)


@functools.total_ordering
class Version:
    """An immutable semantic version.

    Build metadata is kept for display but ignored by ordering and equality.
    Use `Version.parse` to create instances from text.
    """

    __slots__ = ("major", "minor", "patch", "prerelease", "build", "_key")

    def __init__(self, major, minor, patch, prerelease=(), build=()):
        set_attr = object.__setattr__
        set_attr(self, "major", major)
        set_attr(self, "minor", minor)
        set_attr(self, "patch", patch)
        set_attr(self, "prerelease", tuple(prerelease))
        set_attr(self, "build", tuple(build))
        set_attr(self, "_key", _precedence_key(major, minor, patch, self.prerelease))

    def __setattr__(self, name, value):
        raise AttributeError("Version objects are immutable")

    def __reduce__(self):
        return (
            self.__class__,
            (self.major, self.minor, self.patch, self.prerelease, self.build),
        )

    @classmethod
    def parse(cls, text):
        """Parse `MAJOR.MINOR.PATCH[-PRERELEASE][+BUILD]`; raise ValueError if invalid."""
        if not isinstance(text, str):
            raise ValueError(f"expected a version string, not {type(text).__name__}")
        match = _VERSION_RE.fullmatch(text)
        if match is None:
            raise ValueError(f"invalid semantic version: {text!r}")
        major, minor, patch, prerelease, build = match.groups()
        prerelease_ids = ()
        if prerelease:
            prerelease_ids = tuple(
                _prerelease_identifier(identifier, text)
                for identifier in prerelease.split(".")
            )
        build_ids = tuple(build.split(".")) if build else ()
        return cls(int(major), int(minor), int(patch), prerelease_ids, build_ids)

    def __str__(self):
        text = f"{self.major}.{self.minor}.{self.patch}"
        if self.prerelease:
            text += "-" + ".".join(str(p) for p in self.prerelease)
        if self.build:
            text += "+" + ".".join(self.build)
        return text

    def __repr__(self):
        return f"Version.parse({str(self)!r})"

    def __eq__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._key == other._key

    def __lt__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._key < other._key

    def __hash__(self):
        return hash(self._key)


def sort_versions(versions):
    """Return the version strings sorted ascending by precedence.

    Strings of equal precedence keep their input order. Raise ValueError if any
    string is not a valid version.
    """
    parsed = [(Version.parse(text), text) for text in versions]
    parsed.sort(key=lambda pair: pair[0])  # list.sort is stable
    return [text for _, text in parsed]
