"""Semantic versions (SemVer 2.0): parsing, precedence and sorting."""

import re
from dataclasses import dataclass
from functools import total_ordering

_NUMBER = re.compile(r"0|[1-9][0-9]*")
_IDENTIFIER = re.compile(r"[0-9A-Za-z-]+")


def _prerelease_identifier(text, source):
    if not _IDENTIFIER.fullmatch(text):
        raise ValueError(f"invalid prerelease identifier in {source!r}")
    if text.isdigit():
        if len(text) > 1 and text[0] == "0":
            raise ValueError(f"numeric prerelease identifier has leading zero in {source!r}")
        return int(text)
    return text


def _build_identifier(text, source):
    if not _IDENTIFIER.fullmatch(text):
        raise ValueError(f"invalid build identifier in {source!r}")
    return text


@total_ordering
@dataclass(frozen=True, eq=False, repr=False)
class Version:
    """A semantic version. Use ``Version.parse`` to build one from text.

    Ordering follows SemVer precedence. BUILD metadata is ignored by
    comparison, equality and hashing.
    """

    major: int
    minor: int
    patch: int
    prerelease: tuple = ()
    build: tuple = ()

    @classmethod
    def parse(cls, text):
        """Parse ``MAJOR.MINOR.PATCH[-PRERELEASE][+BUILD]``; raise ValueError if invalid."""
        if not isinstance(text, str):
            raise TypeError(f"version must be a str, not {type(text).__name__}")
        core_and_pre, plus, build_text = text.partition("+")
        core, dash, pre_text = core_and_pre.partition("-")

        numbers = core.split(".")
        if len(numbers) != 3 or not all(_NUMBER.fullmatch(n) for n in numbers):
            raise ValueError(f"invalid version {text!r}")

        prerelease = ()
        if dash:
            prerelease = tuple(_prerelease_identifier(p, text) for p in pre_text.split("."))
        build = ()
        if plus:
            build = tuple(_build_identifier(b, text) for b in build_text.split("."))

        major, minor, patch = (int(n) for n in numbers)
        return cls(major, minor, patch, prerelease, build)

    @property
    def core(self):
        """The ``(major, minor, patch)`` triple."""
        return (self.major, self.minor, self.patch)

    def _precedence(self):
        if not self.prerelease:
            # A release sorts above every prerelease of the same core.
            return (self.major, self.minor, self.patch, 1, ())
        # Numeric identifiers sort below alphanumeric ones; each kind compares naturally.
        ids = tuple((0, p) if isinstance(p, int) else (1, p) for p in self.prerelease)
        return (self.major, self.minor, self.patch, 0, ids)

    def __eq__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._precedence() == other._precedence()

    def __lt__(self, other):
        if not isinstance(other, Version):
            return NotImplemented
        return self._precedence() < other._precedence()

    def __hash__(self):
        return hash(self._precedence())

    def __str__(self):
        text = f"{self.major}.{self.minor}.{self.patch}"
        if self.prerelease:
            text += "-" + ".".join(str(p) for p in self.prerelease)
        if self.build:
            text += "+" + ".".join(self.build)
        return text

    def __repr__(self):
        return f"Version({str(self)!r})"


def sort_versions(versions):
    """Return the version strings sorted ascending by precedence.

    Versions that differ only in BUILD keep their input order. Raises
    ValueError if any string is not a valid version.
    """
    parsed = [(Version.parse(text), text) for text in versions]
    parsed.sort(key=lambda pair: pair[0])  # sort() is stable
    return [text for _, text in parsed]
