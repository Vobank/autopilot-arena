"""The Version type: parsing, canonical text and SemVer 2.0 precedence."""

import re

__all__ = ["Version"]

_NUMERIC = re.compile(r"0|[1-9][0-9]*")
_IDENTIFIER = re.compile(r"[0-9A-Za-z-]+")
_DIGITS = re.compile(r"[0-9]+")


def _parse_number(text, name):
    if not _NUMERIC.fullmatch(text):
        raise ValueError(f"invalid {name} number: {text!r}")
    return int(text)


def _parse_identifiers(text, name, numeric_no_leading_zero):
    """Split a dot-separated identifier list and validate each identifier."""
    identifiers = text.split(".")
    for ident in identifiers:
        if not _IDENTIFIER.fullmatch(ident):
            raise ValueError(f"invalid {name} identifier: {ident!r}")
        if numeric_no_leading_zero and _DIGITS.fullmatch(ident) and len(ident) > 1 and ident[0] == "0":
            raise ValueError(f"numeric {name} identifier has a leading zero: {ident!r}")
    return identifiers


class Version:
    """An immutable semantic version (SemVer 2.0).

    Ordering and equality follow SemVer precedence; BUILD metadata is ignored
    by both, and ``hash`` is consistent with ``==``.
    """

    __slots__ = ("_major", "_minor", "_patch", "_prerelease", "_build", "_sort_key")

    def __init__(self, major, minor, patch, prerelease=(), build=()):
        for value in (major, minor, patch):
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ValueError(f"version numbers must be non-negative integers, got {value!r}")
        self._major = major
        self._minor = minor
        self._patch = patch
        self._prerelease = tuple(prerelease)
        self._build = tuple(build)
        self._sort_key = self._make_sort_key()

    @classmethod
    def parse(cls, text):
        """Parse ``MAJOR.MINOR.PATCH[-PRERELEASE][+BUILD]``; raise ValueError if invalid."""
        if not isinstance(text, str):
            raise TypeError(f"version must be a string, not {type(text).__name__}")

        core_and_pre, plus, build_text = text.partition("+")
        build = ()
        if plus:
            build = tuple(_parse_identifiers(build_text, "build", numeric_no_leading_zero=False))

        core, dash, pre_text = core_and_pre.partition("-")
        prerelease = ()
        if dash:
            prerelease = tuple(
                int(ident) if _DIGITS.fullmatch(ident) else ident
                for ident in _parse_identifiers(pre_text, "prerelease", numeric_no_leading_zero=True)
            )

        parts = core.split(".")
        if len(parts) != 3:
            raise ValueError(f"expected MAJOR.MINOR.PATCH, got {text!r}")
        major, minor, patch = (_parse_number(part, "version") for part in parts)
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

    @property
    def core(self):
        """The (major, minor, patch) triple."""
        return (self._major, self._minor, self._patch)

    def _make_sort_key(self):
        if self._prerelease:
            # Numeric identifiers sort below alphanumeric ones; a longer list wins a tie
            # because a prefix tuple compares lower than its extensions.
            pre_key = (0, tuple((0, ident) if isinstance(ident, int) else (1, ident)
                                for ident in self._prerelease))
        else:
            # A release outranks every prerelease of the same core.
            pre_key = (1, ())
        return (self._major, self._minor, self._patch) + pre_key

    def __str__(self):
        text = f"{self._major}.{self._minor}.{self._patch}"
        if self._prerelease:
            text += "-" + ".".join(str(ident) for ident in self._prerelease)
        if self._build:
            text += "+" + ".".join(self._build)
        return text

    def __repr__(self):
        return f"Version.parse({str(self)!r})"

    def __hash__(self):
        return hash(self._sort_key)

    def __eq__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._sort_key == other._sort_key

    def __ne__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._sort_key != other._sort_key

    def __lt__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._sort_key < other._sort_key

    def __le__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._sort_key <= other._sort_key

    def __gt__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._sort_key > other._sort_key

    def __ge__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._sort_key >= other._sort_key
