"""Semantic versions (SemVer 2.0): parsing, canonical text and precedence."""

import re

_NUMBER = r"0|[1-9][0-9]*"
_IDENT = r"[0-9A-Za-z-]+"
_IDENT_RE = re.compile(_IDENT)
# Python limits int<->str conversion to 4300 digits; stay well below it.
MAX_DIGITS = 4000
_LIMIT = 10 ** MAX_DIGITS
_VERSION_RE = re.compile(
    rf"({_NUMBER})\.({_NUMBER})\.({_NUMBER})"
    rf"(?:-({_IDENT}(?:\.{_IDENT})*))?"
    rf"(?:\+({_IDENT}(?:\.{_IDENT})*))?"
)


def _check_number(number, name):
    """A version number must convert to int and back to str (MAX_DIGITS digits)."""
    if number >= _LIMIT:
        raise ValueError(f"{name} too large: more than {MAX_DIGITS} digits")
    return number


def _check_identifier(ident, numeric_ok):
    """Non-empty [0-9A-Za-z-]; for prerelease (numeric_ok False), digits-only is not a str."""
    if not _IDENT_RE.fullmatch(ident):
        raise ValueError(f"invalid identifier {ident!r}")
    if not numeric_ok and ident.isdigit():
        raise ValueError(f"all-digit prerelease identifier must be int: {ident!r}")


def _prerelease_identifier(ident):
    """Numeric identifiers become int; they must not have leading zeros."""
    if ident.isdigit():
        if len(ident) > 1 and ident[0] == "0":
            raise ValueError(f"leading zero in prerelease identifier {ident!r}")
        if len(ident) > MAX_DIGITS:
            raise ValueError(f"prerelease identifier too large: more than {MAX_DIGITS} digits")
        return int(ident)
    return ident


def _precedence_key(major, minor, patch, prerelease):
    """Tuple whose ordering is SemVer 2.0 precedence (BUILD ignored)."""
    core = (major, minor, patch)
    if not prerelease:
        # A release sorts above any prerelease of the same core.
        return core + (1, ())
    # int < str holds for the tagged pairs, and a longer list sorts higher.
    ids = tuple((0, p) if isinstance(p, int) else (1, p) for p in prerelease)
    return core + (0, ids)


class Version:
    """An immutable semantic version. Build with ``Version.parse``.

    ``==`` and hashing ignore the build metadata, as SemVer requires.
    """

    __slots__ = ("major", "minor", "patch", "prerelease", "build", "_key")

    def __init__(self, major, minor, patch, prerelease=(), build=()):
        for name, number in (("major", major), ("minor", minor), ("patch", patch)):
            if type(number) is not int or number < 0:
                raise ValueError(f"{name} must be a non-negative int, not {number!r}")
            _check_number(number, name)
        if isinstance(prerelease, str) or isinstance(build, str):
            raise ValueError("prerelease and build must be sequences of identifiers, not str")
        prerelease = tuple(prerelease)
        build = tuple(build)
        for ident in prerelease:
            if type(ident) is int:
                if ident < 0:
                    raise ValueError(f"negative prerelease identifier {ident!r}")
                _check_number(ident, "prerelease identifier")
            elif type(ident) is str:
                _check_identifier(ident, numeric_ok=False)
            else:
                raise ValueError(f"prerelease identifier must be int or str: {ident!r}")
        for ident in build:
            if type(ident) is not str:
                raise ValueError(f"build identifier must be str: {ident!r}")
            _check_identifier(ident, numeric_ok=True)
        set_attr = object.__setattr__
        set_attr(self, "major", major)
        set_attr(self, "minor", minor)
        set_attr(self, "patch", patch)
        set_attr(self, "prerelease", prerelease)
        set_attr(self, "build", build)
        set_attr(self, "_key", _precedence_key(major, minor, patch, prerelease))

    def __setattr__(self, name, value):
        raise AttributeError("Version objects are immutable")

    @classmethod
    def parse(cls, text):
        """Parse ``MAJOR.MINOR.PATCH[-PRERELEASE][+BUILD]``; ValueError if invalid."""
        if not isinstance(text, str):
            raise TypeError(f"version must be a str, not {type(text).__name__}")
        match = _VERSION_RE.fullmatch(text)
        if match is None:
            raise ValueError(f"invalid version: {text!r}")
        major, minor, patch, pre, build = match.groups()
        prerelease = tuple(_prerelease_identifier(p) for p in pre.split(".")) if pre else ()
        build_ids = tuple(build.split(".")) if build else ()
        numbers = [major, minor, patch]
        for number, name in zip(numbers, ("major", "minor", "patch")):
            if len(number) > MAX_DIGITS:
                raise ValueError(f"{name} too large: more than {MAX_DIGITS} digits")
        return cls(int(major), int(minor), int(patch), prerelease, build_ids)

    def __str__(self):
        text = f"{self.major}.{self.minor}.{self.patch}"
        if self.prerelease:
            text += "-" + ".".join(str(p) for p in self.prerelease)
        if self.build:
            text += "+" + ".".join(self.build)
        return text

    def __repr__(self):
        return f"Version.parse({str(self)!r})"

    def __reduce__(self):
        # Rebuild through the constructor: slots cannot be restored by setattr.
        return (Version, (self.major, self.minor, self.patch, self.prerelease, self.build))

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
    """Version strings sorted ascending by precedence; equal precedence keeps input order."""
    return sorted(versions, key=Version.parse)
