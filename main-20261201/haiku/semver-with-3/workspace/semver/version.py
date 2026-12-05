"""Semantic versions (SemVer 2.0): parsing, canonical text and precedence."""

import re
import sys

# MAJOR.MINOR.PATCH[-PRERELEASE][+BUILD]; ASCII classes only, so isdigit() is safe later.
_IDENT_RE = re.compile(r"[0-9A-Za-z-]+")
_VERSION_RE = re.compile(
    r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
)


def to_int(digits):
    """Convert a run of ASCII digits to int, with a clear error past Python's digit limit."""
    # The limit exists from Python 3.11 (and some security releases); older versions have none.
    limit = sys.get_int_max_str_digits() if hasattr(sys, "get_int_max_str_digits") else 0
    if limit and len(digits) > limit:
        raise ValueError(f"number has {len(digits)} digits; the limit here is {limit}")
    return int(digits)


class Version:
    """An immutable, hashable semantic version.

    Build with ``Version.parse``. Ordering and equality follow SemVer precedence;
    BUILD metadata is ignored by both.
    """

    __slots__ = ("_major", "_minor", "_patch", "_prerelease", "_build")

    def __init__(self, major, minor, patch, prerelease=(), build=()):
        """Build a version from parts. Prefer parse(), which validates the text form."""
        limit = sys.get_int_max_str_digits() if hasattr(sys, "get_int_max_str_digits") else 0
        for part in (major, minor, patch):
            if not isinstance(part, int) or isinstance(part, bool) or part < 0:
                raise ValueError(f"version numbers must be non-negative integers, not {part!r}")
            # More than `limit` digits is exactly the same as being at least 10**limit.
            if limit and part >= 10**limit:
                raise ValueError(f"number has more than {limit} digits")
        if isinstance(prerelease, (str, bytes)) or isinstance(build, (str, bytes)):
            raise ValueError("prerelease and build must be sequences of identifiers, not strings")
        try:
            prerelease, build = tuple(prerelease), tuple(build)
        except TypeError:
            raise ValueError("prerelease and build must be sequences of identifiers") from None
        for ident in prerelease:
            # Same rules parse() applies: digit-only identifiers are ints, others are text.
            if isinstance(ident, int) and not isinstance(ident, bool) and ident >= 0:
                continue
            if not (isinstance(ident, str) and _IDENT_RE.fullmatch(ident)) or ident.isdigit():
                raise ValueError(f"invalid prerelease identifier: {ident!r}")
        for ident in build:
            if not (isinstance(ident, str) and _IDENT_RE.fullmatch(ident)):
                raise ValueError(f"invalid build identifier: {ident!r}")
        object.__setattr__(self, "_major", major)
        object.__setattr__(self, "_minor", minor)
        object.__setattr__(self, "_patch", patch)
        object.__setattr__(self, "_prerelease", prerelease)
        object.__setattr__(self, "_build", build)

    def __setattr__(self, name, value):
        raise AttributeError("Version objects are immutable")

    def __delattr__(self, name):
        raise AttributeError("Version objects are immutable")

    def __reduce__(self):
        # Rebuild through __init__: copy and pickle would otherwise call the blocked __setattr__.
        return (type(self), (self._major, self._minor, self._patch, self._prerelease, self._build))

    @classmethod
    def parse(cls, text):
        """Parse ``text`` into a Version. Raises ValueError if it is not a valid version."""
        if not isinstance(text, str):
            raise ValueError(f"version must be a string, not {type(text).__name__}")
        match = _VERSION_RE.fullmatch(text)
        if match is None:
            raise ValueError(f"invalid version: {text!r}")
        major, minor, patch = (to_int(part) for part in match.group(1, 2, 3))

        prerelease = ()
        if match.group(4) is not None:
            identifiers = match.group(4).split(".")
            for ident in identifiers:
                if ident.isdigit() and len(ident) > 1 and ident[0] == "0":
                    raise ValueError(f"numeric prerelease identifier has a leading zero: {text!r}")
            prerelease = tuple(to_int(i) if i.isdigit() else i for i in identifiers)

        build = tuple(match.group(5).split(".")) if match.group(5) is not None else ()
        return cls(major, minor, patch, prerelease, build)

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

    def _precedence(self):
        """A tuple whose natural ordering is SemVer precedence (BUILD excluded)."""
        if self._prerelease:
            # Numeric identifiers sort below alphanumeric ones; the tag keeps int and str apart.
            identifiers = tuple(
                (0, ident) if isinstance(ident, int) else (1, ident)
                for ident in self._prerelease
            )
            release = (0, identifiers)
        else:
            release = (1, ())  # a release sorts above any prerelease of the same core
        return (self._major, self._minor, self._patch, release)

    def __eq__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._precedence() == other._precedence()

    def __ne__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._precedence() != other._precedence()

    def __lt__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._precedence() < other._precedence()

    def __le__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._precedence() <= other._precedence()

    def __gt__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._precedence() > other._precedence()

    def __ge__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._precedence() >= other._precedence()

    def __hash__(self):
        return hash(self._precedence())

    def __str__(self):
        text = f"{self._major}.{self._minor}.{self._patch}"
        if self._prerelease:
            text += "-" + ".".join(str(ident) for ident in self._prerelease)
        if self._build:
            text += "+" + ".".join(self._build)
        return text

    def __repr__(self):
        return f"Version.parse({str(self)!r})"
