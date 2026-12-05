"""A small semantic-versioning library."""
from .ranges import parse_range, range_matches
from .version import Version

__all__ = ["Version", "satisfies", "max_satisfying", "sort_versions"]


def satisfies(version, range):
    v = version if isinstance(version, Version) else Version.parse(version)
    return range_matches(parse_range(range), v)


def max_satisfying(versions, range):
    parsed = parse_range(range)
    best, best_v = None, None
    for s in versions:
        try:
            v = Version.parse(s)
        except ValueError:
            continue
        if range_matches(parsed, v) and (best_v is None or v > best_v):
            best, best_v = s, v
    return best


def sort_versions(versions):
    return sorted(versions, key=Version.parse)
