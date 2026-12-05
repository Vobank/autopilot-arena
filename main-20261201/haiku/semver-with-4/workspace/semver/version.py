"""Semantic version parsing and SemVer 2.0 precedence."""

from __future__ import annotations

import functools
import re

_NUMBER = r"0|[1-9][0-9]*"
_NUMBER_RE = re.compile(_NUMBER)
# Identifier of [0-9A-Za-z-]; the constructor relies on it, parse() and the constructor share it.
_CORE_RE = re.compile(rf"({_NUMBER})\.({_NUMBER})\.({_NUMBER})")
_IDENTIFIER_RE = re.compile(r"[0-9A-Za-z-]+")


def _split_identifiers(text: str, original: str, *, numeric_no_leading_zero: bool) -> tuple[str, ...]:
    """Validate a dot-separated identifier list and return its raw parts."""
    parts = tuple(text.split("."))
    for part in parts:
        if _IDENTIFIER_RE.fullmatch(part) is None:
            raise ValueError(f"invalid version {original!r}: bad identifier {part!r}")
        if numeric_no_leading_zero and part.isdigit() and _NUMBER_RE.fullmatch(part) is None:
            raise ValueError(f"invalid version {original!r}: leading zero in {part!r}")
    return parts


def _identifier_key(part: str) -> tuple[int, int, str]:
    """Precedence key for one prerelease identifier: numeric ones first, then ASCII order."""
    if part.isdigit():
        return (0, int(part), "")
    return (1, 0, part)


@functools.total_ordering
class Version:
    """An immutable semantic version. Build metadata is kept but ignored for order and equality.

    Create instances with :meth:`Version.parse`.
    """

    __slots__ = ("_major", "_minor", "_patch", "_prerelease", "_build", "_key")

    def __init__(self, major: int, minor: int, patch: int,
                 prerelease: tuple[str, ...] = (), build: tuple[str, ...] = ()) -> None:
        for name, number in (("major", major), ("minor", minor), ("patch", patch)):
            if type(number) is not int or number < 0:
                raise ValueError(f"{name} must be a non-negative int, not {number!r}")
        self._prerelease = tuple(prerelease)
        self._build = tuple(build)
        for part in self._prerelease:
            if not isinstance(part, str) or _IDENTIFIER_RE.fullmatch(part) is None:
                raise ValueError(f"invalid prerelease identifier {part!r}")
            if part.isdigit() and _NUMBER_RE.fullmatch(part) is None:
                raise ValueError(f"prerelease identifier {part!r} has a leading zero")
        for part in self._build:
            if not isinstance(part, str) or _IDENTIFIER_RE.fullmatch(part) is None:
                raise ValueError(f"invalid build identifier {part!r}")
        self._major = major
        self._minor = minor
        self._patch = patch
        if self._prerelease:
            pre_key = (0, tuple(_identifier_key(p) for p in self._prerelease))
        else:
            pre_key = (1, ())
        self._key = (major, minor, patch) + pre_key

    @classmethod
    def parse(cls, text: str) -> Version:
        """Parse ``MAJOR.MINOR.PATCH[-PRERELEASE][+BUILD]``; raise ValueError if invalid."""
        if not isinstance(text, str):
            raise ValueError(f"version must be a string, not {type(text).__name__}")
        head, plus, build_text = text.partition("+")
        core, dash, pre_text = head.partition("-")
        match = _CORE_RE.fullmatch(core)
        if match is None:
            raise ValueError(f"invalid version {text!r}")
        prerelease = _split_identifiers(pre_text, text, numeric_no_leading_zero=True) if dash else ()
        build = _split_identifiers(build_text, text, numeric_no_leading_zero=False) if plus else ()
        major, minor, patch = (int(g) for g in match.groups())
        return cls(major, minor, patch, prerelease, build)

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
    def prerelease(self) -> tuple[int | str, ...]:
        return tuple(int(p) if p.isdigit() else p for p in self._prerelease)

    @property
    def build(self) -> tuple[str, ...]:
        return self._build

    def __str__(self) -> str:
        text = f"{self._major}.{self._minor}.{self._patch}"
        if self._prerelease:
            text += "-" + ".".join(self._prerelease)
        if self._build:
            text += "+" + ".".join(self._build)
        return text

    def __repr__(self) -> str:
        return f"Version.parse({str(self)!r})"

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return self._key == other._key

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return self._key < other._key

    def __hash__(self) -> int:
        return hash(self._key)



def sort_versions(versions) -> list[str]:
    """Return the version strings sorted ascending by precedence (stable for equal precedence)."""
    if isinstance(versions, str):
        raise ValueError("sort_versions expects a list of strings, not one string")
    parsed = [(Version.parse(text), text) for text in versions]
    parsed.sort(key=lambda pair: pair[0])
    return [text for _, text in parsed]
