"""Semantic versions: parsing, canonical text and SemVer 2.0 precedence."""

import re

__all__ = ["Version", "sort_versions"]

_NUM = r"(?:0|[1-9][0-9]*)"
_PRE_ID = r"(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
_BUILD_ID = r"[0-9A-Za-z-]+"

_VERSION_RE = re.compile(
    rf"({_NUM})\.({_NUM})\.({_NUM})"
    rf"(?:-({_PRE_ID}(?:\.{_PRE_ID})*))?"
    rf"(?:\+({_BUILD_ID}(?:\.{_BUILD_ID})*))?"
)
_PRE_ID_RE = re.compile(_PRE_ID)
_BUILD_ID_RE = re.compile(_BUILD_ID)
_DIGITS_RE = re.compile(r"[0-9]+")


def _check_number(value, what):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{what} must be a non-negative integer, got {value!r}")
    return value


def _prerelease_identifier(value):
    """Normalise one prerelease identifier: all-digit -> int, otherwise str."""
    if isinstance(value, int) and not isinstance(value, bool):
        return _check_number(value, "prerelease identifier")
    if not isinstance(value, str) or not _PRE_ID_RE.fullmatch(value):
        raise ValueError(f"invalid prerelease identifier: {value!r}")
    if _DIGITS_RE.fullmatch(value):
        return int(value)  # _PRE_ID already rejected leading zeros
    return value


class Version:
    """An immutable semantic version, e.g. ``Version.parse("1.2.3-beta.2+build.5")``.

    Ordering and equality follow SemVer 2.0 precedence; the build metadata is
    ignored by both, and ``hash`` agrees with ``==``.
    """

    __slots__ = ("_major", "_minor", "_patch", "_prerelease", "_build")

    def __init__(self, major, minor, patch, prerelease=(), build=()):
        if isinstance(prerelease, str) or isinstance(build, str):
            raise ValueError("prerelease and build must be sequences of identifiers, not str")
        prerelease = tuple(_prerelease_identifier(p) for p in prerelease)
        build = tuple(build)
        for b in build:
            if not isinstance(b, str) or not _BUILD_ID_RE.fullmatch(b):
                raise ValueError(f"invalid build identifier: {b!r}")
        object.__setattr__(self, "_major", _check_number(major, "major"))
        object.__setattr__(self, "_minor", _check_number(minor, "minor"))
        object.__setattr__(self, "_patch", _check_number(patch, "patch"))
        object.__setattr__(self, "_prerelease", prerelease)
        object.__setattr__(self, "_build", build)

    def __setattr__(self, name, value):
        raise AttributeError("Version objects are immutable")

    def __delattr__(self, name):
        raise AttributeError("Version objects are immutable")

    @classmethod
    def parse(cls, text):
        """Parse ``MAJOR.MINOR.PATCH[-PRERELEASE][+BUILD]``; raise ValueError if invalid."""
        if not isinstance(text, str):
            raise ValueError(f"version must be a string, got {type(text).__name__}")
        match = _VERSION_RE.fullmatch(text)
        if match is None:
            raise ValueError(f"invalid version: {text!r}")
        major, minor, patch, pre, build = match.groups()
        prerelease = pre.split(".") if pre else ()
        build_ids = build.split(".") if build else ()
        return cls(int(major), int(minor), int(patch), prerelease, build_ids)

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

    def _key(self):
        # A release sorts above any prerelease of the same core; prerelease
        # identifiers are (0, int) < (1, str), so numeric ones sort lower.
        pre = tuple((0, p) if isinstance(p, int) else (1, p) for p in self._prerelease)
        return (self._major, self._minor, self._patch, 0 if pre else 1, pre)

    def __str__(self):
        text = f"{self._major}.{self._minor}.{self._patch}"
        if self._prerelease:
            text += "-" + ".".join(str(p) for p in self._prerelease)
        if self._build:
            text += "+" + ".".join(self._build)
        return text

    def __repr__(self):
        return f"Version({str(self)!r})"

    def __eq__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._key() == other._key()

    def __lt__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._key() < other._key()

    def __le__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._key() <= other._key()

    def __gt__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._key() > other._key()

    def __ge__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._key() >= other._key()

    def __hash__(self):
        return hash(self._key())


def sort_versions(versions):
    """Return the version strings sorted ascending by precedence.

    Versions that differ only in build metadata keep their input order.
    Raises ValueError if any string is not a valid version.
    """
    parsed = [(Version.parse(text), text) for text in versions]
    parsed.sort(key=lambda pair: pair[0]._key())  # sort is stable
    return [text for _, text in parsed]
