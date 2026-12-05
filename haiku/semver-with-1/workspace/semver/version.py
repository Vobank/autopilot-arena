"""Semantic version parsing, SemVer 2.0 precedence and canonical text."""

import re

__all__ = ["Version", "sort_versions"]

_IDENT = r"[0-9A-Za-z-]+"
_IDENTS = rf"{_IDENT}(?:\.{_IDENT})*"
_VERSION_RE = re.compile(
    r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    rf"(?:-({_IDENTS}))?(?:\+({_IDENTS}))?"
)
_DIGITS_RE = re.compile(r"[0-9]+")


def _prerelease_identifiers(text):
    """Split a prerelease string; numeric identifiers become ints."""
    if text is None:
        return ()
    result = []
    for ident in text.split("."):
        if _DIGITS_RE.fullmatch(ident):
            if len(ident) > 1 and ident[0] == "0":
                raise ValueError(f"leading zero in prerelease identifier: {ident!r}")
            result.append(int(ident))
        else:
            result.append(ident)
    return tuple(result)


def _precedence_key(major, minor, patch, prerelease):
    """Key whose tuple order is SemVer 2.0 precedence (build ignored)."""
    if not prerelease:
        pre = (1,)  # a release outranks any prerelease of the same core
    else:
        # Numeric identifiers (0, n) sort below alphanumeric ones (1, s);
        # within each kind the natural order applies; a shorter list sorts first.
        pre = (0, tuple((0, p) if isinstance(p, int) else (1, p) for p in prerelease))
    return (major, minor, patch, pre)


class Version:
    """An immutable semantic version.

    Ordering follows SemVer 2.0 precedence. Build metadata is ignored for
    ordering and equality, and ``hash`` is consistent with ``==``.
    """

    __slots__ = ("major", "minor", "patch", "prerelease", "build", "_key")

    def __init__(self, major, minor, patch, prerelease=(), build=()):
        for name, value in (("major", major), ("minor", minor), ("patch", patch)):
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ValueError(f"{name} must be a non-negative int, not {value!r}")
        prerelease = tuple(prerelease)
        build = tuple(build)
        object.__setattr__(self, "major", major)
        object.__setattr__(self, "minor", minor)
        object.__setattr__(self, "patch", patch)
        object.__setattr__(self, "prerelease", prerelease)
        object.__setattr__(self, "build", build)
        object.__setattr__(self, "_key", _precedence_key(major, minor, patch, prerelease))

    def __setattr__(self, name, value):
        raise AttributeError("Version is immutable")

    def __delattr__(self, name):
        raise AttributeError("Version is immutable")

    @classmethod
    def parse(cls, text):
        """Parse ``MAJOR.MINOR.PATCH[-PRERELEASE][+BUILD]``; raise ValueError if invalid."""
        if not isinstance(text, str):
            raise ValueError(f"version must be a string, not {type(text).__name__}")
        match = _VERSION_RE.fullmatch(text)
        if match is None:
            raise ValueError(f"invalid version: {text!r}")
        major, minor, patch, pre, build = match.groups()
        return cls(
            int(major),
            int(minor),
            int(patch),
            _prerelease_identifiers(pre),
            build.split(".") if build else (),
        )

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

    def __ne__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._key != other._key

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

    Equal-precedence versions (differing only in build metadata) keep their
    input order. An invalid string raises ValueError.
    """
    parsed = [(Version.parse(text), text) for text in versions]
    parsed.sort(key=lambda pair: pair[0])  # sort is stable
    return [text for _, text in parsed]
