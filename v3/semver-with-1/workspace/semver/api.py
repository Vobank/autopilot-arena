"""Public helper functions."""

from .ranges import Range
from .version import Version


def _as_version(version):
    return version if isinstance(version, Version) else Version.parse(version)


def _check_iterable(versions):
    if isinstance(versions, str):
        raise TypeError("versions must be an iterable of version strings, not a single string")


def satisfies(version, range):
    """True if `version` (Version or str) satisfies `range`; ValueError if either is invalid."""
    v = _as_version(version)
    return Range(range).matches(v)


def max_satisfying(versions, range):
    """The highest valid version string satisfying `range`, as given, or None."""
    parsed = Range(range)
    _check_iterable(versions)
    best, best_v = None, None
    for text in versions:
        try:
            v = Version.parse(text)
        except ValueError:
            continue
        if parsed.matches(v) and (best_v is None or v > best_v):
            best, best_v = text, v
    return best


def sort_versions(versions):
    """Version strings sorted ascending by precedence (stable); ValueError on invalid input."""
    _check_iterable(versions)
    keyed = [(Version.parse(text), text) for text in versions]
    keyed.sort(key=lambda pair: pair[0])
    return [text for _, text in keyed]
