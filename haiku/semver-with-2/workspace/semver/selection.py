"""Helpers that pick and order versions given as strings."""

from .ranges import _parse_range, _set_matches
from .version import Version

__all__ = ["max_satisfying", "sort_versions"]


def max_satisfying(versions, range_text):
    """Return the highest of ``versions`` that satisfies the range, as given, or None.

    Strings that are not valid versions are skipped. Among versions of equal precedence
    (differing only in build metadata) the first one wins.
    """
    sets = _parse_range(range_text)  # an invalid range raises even when nothing matches
    best_text = None
    best = None
    for text in versions:
        try:
            candidate = Version.parse(text)
        except (TypeError, ValueError):
            continue
        if best is not None and candidate <= best:
            continue
        if any(_set_matches(comparators, candidate) for comparators in sets):
            best_text, best = text, candidate
    return best_text


def sort_versions(versions):
    """Return the version strings sorted ascending by precedence (stable for equal precedence)."""
    parsed = [(Version.parse(text), text) for text in versions]
    parsed.sort(key=lambda pair: pair[0])
    return [text for _, text in parsed]
