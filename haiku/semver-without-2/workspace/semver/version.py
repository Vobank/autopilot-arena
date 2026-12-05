"""Parsing and precedence of semantic versions (SemVer 2.0)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import total_ordering

_NUMERIC = r"0|[1-9][0-9]*"
_PRERELEASE_ID = rf"(?:{_NUMERIC}|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
_BUILD_ID = r"[0-9A-Za-z-]+"

VERSION_RE = re.compile(
    rf"(?P<major>{_NUMERIC})\.(?P<minor>{_NUMERIC})\.(?P<patch>{_NUMERIC})"
    rf"(?:-(?P<prerelease>{_PRERELEASE_ID}(?:\.{_PRERELEASE_ID})*))?"
    rf"(?:\+(?P<build>{_BUILD_ID}(?:\.{_BUILD_ID})*))?"
)


def _identifier(text: str) -> int | str:
    """Numeric prerelease identifiers become ints; all others stay strings."""
    return int(text) if text.isdigit() else text


@total_ordering
@dataclass(frozen=True, eq=False)
class Version:
    """An immutable semantic version. Build metadata is ignored for ordering and equality."""

    major: int
    minor: int
    patch: int
    prerelease: tuple[int | str, ...] = ()
    build: tuple[str, ...] = ()

    @classmethod
    def parse(cls, text: str) -> Version:
        """Parse ``MAJOR.MINOR.PATCH[-PRERELEASE][+BUILD]``; raise ValueError if invalid."""
        match = VERSION_RE.fullmatch(text)
        if match is None:
            raise ValueError(f"invalid semantic version: {text!r}")
        prerelease = match["prerelease"]
        build = match["build"]
        return cls(
            int(match["major"]),
            int(match["minor"]),
            int(match["patch"]),
            tuple(_identifier(part) for part in prerelease.split(".")) if prerelease else (),
            tuple(build.split(".")) if build else (),
        )

    def _precedence(self) -> tuple:
        if self.prerelease:
            # Numeric identifiers sort below alphanumeric ones; a longer list wins a tie.
            idents = tuple((0, part) if isinstance(part, int) else (1, part) for part in self.prerelease)
            pre: tuple = (0, idents)
        else:
            # A release outranks any prerelease of the same MAJOR.MINOR.PATCH.
            pre = (1,)
        return (self.major, self.minor, self.patch, pre)

    def __str__(self) -> str:
        text = f"{self.major}.{self.minor}.{self.patch}"
        if self.prerelease:
            text += "-" + ".".join(str(part) for part in self.prerelease)
        if self.build:
            text += "+" + ".".join(self.build)
        return text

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
