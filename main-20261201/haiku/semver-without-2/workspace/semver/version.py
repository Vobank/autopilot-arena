"""Semantic versions as defined by SemVer 2.0.0."""

from __future__ import annotations

import re
from typing import Iterable, Union

_NUMBER = r"0|[1-9][0-9]*"
_PRERELEASE_ID = r"0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*"
_BUILD_ID = r"[0-9A-Za-z-]+"

_VERSION_RE = re.compile(
    rf"(?P<major>{_NUMBER})\.(?P<minor>{_NUMBER})\.(?P<patch>{_NUMBER})"
    rf"(?:-(?P<prerelease>(?:{_PRERELEASE_ID})(?:\.(?:{_PRERELEASE_ID}))*))?"
    rf"(?:\+(?P<build>(?:{_BUILD_ID})(?:\.(?:{_BUILD_ID}))*))?"
)

Identifier = Union[int, str]


def _prerelease_identifier(text: str) -> Identifier:
    return int(text) if text.isdigit() else text


class Version:
    """An immutable semantic version.

    Build metadata takes no part in ordering or equality, so ``1.0.0+a == 1.0.0+b``.
    Use :meth:`parse` to build instances from text; the constructor does not validate.
    """

    __slots__ = ("_major", "_minor", "_patch", "_prerelease", "_build", "_key")

    def __init__(
        self,
        major: int,
        minor: int,
        patch: int,
        prerelease: tuple = (),
        build: tuple = (),
    ) -> None:
        self._major = major
        self._minor = minor
        self._patch = patch
        self._prerelease = tuple(prerelease)
        self._build = tuple(build)
        # Precedence key. A release sorts above any prerelease of the same core version,
        # hence the 1 vs 0 flag. Numeric identifiers sort below alphanumeric ones.
        if self._prerelease:
            ids = tuple((0, p) if isinstance(p, int) else (1, p) for p in self._prerelease)
            self._key = (major, minor, patch, 0, ids)
        else:
            self._key = (major, minor, patch, 1, ())

    @classmethod
    def parse(cls, text: str) -> Version:
        """Parse ``MAJOR.MINOR.PATCH[-PRERELEASE][+BUILD]``; raise ValueError if invalid."""
        if not isinstance(text, str):
            raise TypeError(f"version must be a str, not {type(text).__name__}")
        match = _VERSION_RE.fullmatch(text)
        if match is None:
            raise ValueError(f"invalid semantic version: {text!r}")
        prerelease = match["prerelease"]
        build = match["build"]
        return cls(
            int(match["major"]),
            int(match["minor"]),
            int(match["patch"]),
            tuple(_prerelease_identifier(p) for p in prerelease.split(".")) if prerelease else (),
            tuple(build.split(".")) if build else (),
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

    def __str__(self) -> str:
        text = f"{self._major}.{self._minor}.{self._patch}"
        if self._prerelease:
            text += "-" + ".".join(str(p) for p in self._prerelease)
        if self._build:
            text += "+" + ".".join(self._build)
        return text

    def __repr__(self) -> str:
        return f"Version.parse({str(self)!r})"

    def __hash__(self) -> int:
        return hash(self._key)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return self._key == other._key

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return self._key < other._key

    def __le__(self, other: object) -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return self._key <= other._key

    def __gt__(self, other: object) -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return self._key > other._key

    def __ge__(self, other: object) -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return self._key >= other._key


def sort_versions(versions: Iterable[str]) -> list[str]:
    """Return the version strings sorted ascending by precedence.

    Versions that differ only in build metadata keep their input order.
    Raises ValueError if any string is not a valid version.
    """
    parsed = [(Version.parse(text), text) for text in versions]
    parsed.sort(key=lambda pair: pair[0])
    return [text for _, text in parsed]
