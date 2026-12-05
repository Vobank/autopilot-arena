"""Semantic versions (SemVer 2.0.0): parsing, precedence and sorting."""

from __future__ import annotations

import functools
import operator
import re
from typing import Iterable

NUMERIC_RE = re.compile(r"0|[1-9][0-9]*")
_IDENTIFIERS = r"[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*"
_IDENTIFIERS_RE = re.compile(_IDENTIFIERS)
_VERSION_RE = re.compile(
    rf"(?P<major>{NUMERIC_RE.pattern})\.(?P<minor>{NUMERIC_RE.pattern})"
    rf"\.(?P<patch>{NUMERIC_RE.pattern})"
    rf"(?:-(?P<prerelease>{_IDENTIFIERS}))?"
    rf"(?:\+(?P<build>{_IDENTIFIERS}))?"
)


def parse_prerelease(text: str) -> tuple:
    """Split a prerelease string into identifiers (all-digit ones become int)."""
    if not _IDENTIFIERS_RE.fullmatch(text):
        raise ValueError(f"invalid prerelease: {text!r}")
    identifiers = []
    for identifier in text.split("."):
        if identifier.isdigit():
            if len(identifier) > 1 and identifier[0] == "0":
                raise ValueError(f"numeric prerelease identifier has a leading zero: {identifier!r}")
            identifiers.append(int(identifier))
        else:
            identifiers.append(identifier)
    return tuple(identifiers)


def parse_build(text: str) -> tuple:
    """Split build metadata into its identifiers (leading zeros are allowed)."""
    if not _IDENTIFIERS_RE.fullmatch(text):
        raise ValueError(f"invalid build metadata: {text!r}")
    return tuple(text.split("."))


@functools.total_ordering
class Version:
    """An immutable semantic version.

    Ordering and equality follow SemVer precedence; build metadata is ignored
    by both, and ``hash`` is consistent with ``==``.
    """

    __slots__ = ("_major", "_minor", "_patch", "_prerelease", "_build")

    def __init__(
        self,
        major: int,
        minor: int,
        patch: int,
        prerelease: Iterable = (),
        build: Iterable = (),
    ) -> None:
        # Prefer Version.parse() for untrusted input; this takes already-split parts.
        self._major = major
        self._minor = minor
        self._patch = patch
        self._prerelease = tuple(prerelease)
        self._build = tuple(build)

    @classmethod
    def parse(cls, text: str) -> Version:
        """Parse ``MAJOR.MINOR.PATCH[-PRERELEASE][+BUILD]``; raise ValueError if invalid."""
        if not isinstance(text, str):
            raise ValueError(f"version must be a string, not {type(text).__name__}")
        match = _VERSION_RE.fullmatch(text)
        if match is None:
            raise ValueError(f"invalid semantic version: {text!r}")
        prerelease, build = match["prerelease"], match["build"]
        return cls(
            int(match["major"]),
            int(match["minor"]),
            int(match["patch"]),
            parse_prerelease(prerelease) if prerelease else (),
            parse_build(build) if build else (),
        )

    @property
    def major(self) -> int:
        return self._major

    @property
    def minor(self) -> int:
        return self._minor

    @property
    def patch(self) -> int:
        return self._patch

    @property
    def prerelease(self) -> tuple:
        return self._prerelease

    @property
    def build(self) -> tuple:
        return self._build

    def _precedence(self) -> tuple:
        # A release (no prerelease) sorts above any prerelease of the same core:
        # (1,) > (0, ...). Numeric identifiers sort below alphanumeric ones.
        if self._prerelease:
            identifiers = tuple(
                (0, item) if isinstance(item, int) else (1, item) for item in self._prerelease
            )
            tail = (0, identifiers)
        else:
            tail = (1,)
        return (self._major, self._minor, self._patch, tail)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return self._precedence() == other._precedence()

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return self._precedence() < other._precedence()

    def __hash__(self) -> int:
        return hash(self._precedence())

    def __str__(self) -> str:
        text = f"{self._major}.{self._minor}.{self._patch}"
        if self._prerelease:
            text += "-" + ".".join(str(item) for item in self._prerelease)
        if self._build:
            text += "+" + ".".join(self._build)
        return text

    def __repr__(self) -> str:
        return f"Version.parse({str(self)!r})"


def sort_versions(versions: Iterable[str]) -> list[str]:
    """Return the version strings sorted ascending by precedence.

    Versions that differ only in build metadata keep their input order.
    Raises ValueError if any string is not a valid version.
    """
    parsed = [(Version.parse(text), text) for text in versions]
    parsed.sort(key=operator.itemgetter(0))  # stable: ties keep input order
    return [text for _, text in parsed]
