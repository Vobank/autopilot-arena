"""Helpers that work on collections of version strings."""

from .ranges import compile_range
from .version import Version


def _reject_bare_string(versions):
    # A lone string would be iterated character by character, which is never what the caller meant.
    if isinstance(versions, str):
        raise ValueError("versions must be a list of version strings, not a single string")


def max_satisfying(versions, range_text):
    """Return the highest of `versions` satisfying the range, exactly as given; None if nothing does.

    Strings that are not valid versions are skipped. Among equal precedence the first one wins.
    """
    compiled = compile_range(range_text)
    _reject_bare_string(versions)
    best_text, best = None, None
    for item in versions:
        try:
            version = item if isinstance(item, Version) else Version.parse(item)
        except ValueError:
            continue
        if compiled.matches(version) and (best is None or version > best):
            best_text, best = item, version
    return best_text


def sort_versions(versions):
    """Return the version strings sorted ascending by precedence; equal precedence keeps input order."""
    _reject_bare_string(versions)
    parsed = [(Version.parse(text), text) for text in versions]
    parsed.sort(key=lambda pair: pair[0])
    return [text for _, text in parsed]
