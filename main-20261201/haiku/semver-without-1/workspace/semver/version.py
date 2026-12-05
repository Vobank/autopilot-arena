"""SemVer 2.0 versions: parsing, precedence and sorting."""

import re

_NUMERIC = r"0|[1-9][0-9]*"
_PRERELEASE_ID = r"0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*"
_BUILD_ID = r"[0-9A-Za-z-]+"

_VERSION_RE = re.compile(
    rf"({_NUMERIC})\.({_NUMERIC})\.({_NUMERIC})"
    rf"(?:-((?:{_PRERELEASE_ID})(?:\.(?:{_PRERELEASE_ID}))*))?"
    rf"(?:\+({_BUILD_ID}(?:\.{_BUILD_ID})*))?"
)


class Version:
    """An immutable SemVer 2.0 version.

    Use :meth:`parse` to build instances from text. Ordering and equality
    follow SemVer precedence and ignore build metadata.
    """

    __slots__ = ("major", "minor", "patch", "prerelease", "build", "_key")

    def __init__(self, major, minor, patch, prerelease=(), build=()):
        # Fields are assumed to be validated already; use Version.parse for text.
        prerelease = tuple(prerelease)
        pre_key = tuple((0, p) if isinstance(p, int) else (1, p) for p in prerelease)
        # A release (no prerelease) sorts above any prerelease of the same core.
        key = (major, minor, patch, 0 if prerelease else 1, pre_key)
        _set = object.__setattr__
        _set(self, "major", major)
        _set(self, "minor", minor)
        _set(self, "patch", patch)
        _set(self, "prerelease", prerelease)
        _set(self, "build", tuple(build))
        _set(self, "_key", key)

    def __setattr__(self, name, value):
        raise AttributeError(f"{type(self).__name__} objects are immutable")

    @classmethod
    def parse(cls, text):
        """Parse ``MAJOR.MINOR.PATCH[-PRERELEASE][+BUILD]``.

        Raises ValueError if ``text`` is not a valid version.
        """
        if not isinstance(text, str):
            raise TypeError(f"version must be a str, not {type(text).__name__}")
        match = _VERSION_RE.fullmatch(text)
        if match is None:
            raise ValueError(f"invalid version: {text!r}")
        major, minor, patch, pre, build = match.groups()
        prerelease = tuple(int(p) if p.isdigit() else p for p in pre.split(".")) if pre else ()
        build_ids = tuple(build.split(".")) if build else ()
        return cls(int(major), int(minor), int(patch), prerelease, build_ids)

    @property
    def core(self):
        """The ``(major, minor, patch)`` triple."""
        return (self.major, self.minor, self.patch)

    def __str__(self):
        text = f"{self.major}.{self.minor}.{self.patch}"
        if self.prerelease:
            text += "-" + ".".join(str(p) for p in self.prerelease)
        if self.build:
            text += "+" + ".".join(self.build)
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

    Versions that differ only in build metadata keep their input order.
    Raises ValueError if any string is not a valid version.
    """
    parsed = [(Version.parse(text), text) for text in versions]
    parsed.sort(key=lambda pair: pair[0])  # sort is stable
    return [text for _, text in parsed]
