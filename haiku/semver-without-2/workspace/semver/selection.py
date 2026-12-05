"""Helpers that pick or order version strings."""

from __future__ import annotations

from collections.abc import Iterable

from .ranges import parse_range
from .version import Version


def max_satisfying(versions: Iterable[str], range_: str) -> str | None:
    """Return the highest of ``versions`` satisfying ``range_``, as given, or None.

    Invalid version strings are skipped. Among equal-precedence candidates (differing only in
    build metadata) the first one wins.
    """
    clauses = parse_range(range_)
    best_text: str | None = None
    best: Version | None = None
    for text in versions:
        try:
            version = Version.parse(text)
        except ValueError:
            continue
        if best is not None and version <= best:
            continue
        if any(clause.matches(version) for clause in clauses):
            best_text, best = text, version
    return best_text


def sort_versions(versions: Iterable[str]) -> list[str]:
    """Sort version strings ascending by precedence; equal-precedence versions keep input order."""
    keyed = [(Version.parse(text), text) for text in versions]
    keyed.sort(key=lambda pair: pair[0])  # sort is stable
    return [text for _, text in keyed]
