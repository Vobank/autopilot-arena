"""Helpers that work on lists of version strings."""

from .ranges import parse_range
from .version import Version


def _check_versions_argument(versions):
    """Reject a single string/bytes or None: iterating those would give nonsense or a TypeError."""
    if versions is None or isinstance(versions, (str, bytes)) or not hasattr(versions, "__iter__"):
        raise ValueError("versions must be an iterable of version strings")


def max_satisfying(versions, range_text):
    """Return the highest of ``versions`` that satisfies ``range_text``, as given, or None.

    Strings that are not valid versions are skipped. Among versions of equal precedence
    (they differ only in BUILD) the first one in ``versions`` wins. Raises ValueError if the
    range is invalid, even when there is nothing to match.
    """
    _check_versions_argument(versions)
    sets = parse_range(range_text)
    best_version = None
    best_text = None
    for text in versions:
        if not isinstance(text, str):
            continue
        try:
            version = Version.parse(text)
        except ValueError:
            continue
        if not any(s.matches(version) for s in sets):
            continue
        if best_version is None or version > best_version:
            best_version, best_text = version, text
    return best_text


def sort_versions(versions):
    """Return ``versions`` sorted ascending by precedence, as the original strings.

    Versions that differ only in BUILD keep their input order. Raises ValueError if any
    entry is not a valid version.
    """
    _check_versions_argument(versions)
    parsed = [(Version.parse(text), text) for text in versions]
    parsed.sort(key=lambda pair: pair[0])  # sort() is stable
    return [text for _, text in parsed]
