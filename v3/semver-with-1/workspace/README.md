# semver

Semantic versioning library. Not implemented yet.

## Range syntax

- Sets joined by `||`; comparators in a set separated by whitespace (AND); empty = any.
- Operators `< <= > >= =` (no space before the version); partial versions and wildcards (`1`, `1.2`, `1.x`, `*`).
- `^1.2.3`, `~1.2.3` (full version required) and hyphen ranges `1.2 - 2.3.4`.
- A prerelease version matches a set only if a comparator written in that set has a prerelease on the same `MAJOR.MINOR.PATCH`.
- Invalid versions or ranges raise `ValueError`.
- Note: an empty set (e.g. a trailing `||`) means "any version", so `^1.2.3 ||` matches everything.
- `max_satisfying` keeps the first of several equal-precedence versions; its items must be strings.

## Development

Python 3.8+; no dependencies. Package metadata is in `pyproject.toml`.
