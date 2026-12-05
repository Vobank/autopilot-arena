# semver

Semantic versioning (SemVer 2.0) for Python 3, standard library only.

```python
from semver import Version, satisfies, max_satisfying, sort_versions

Version.parse("1.2.3-beta.2+build.7") < Version.parse("1.2.3")   # True
satisfies("1.4.0", "^1.2.3 || >=3.0.0")                          # True
max_satisfying(["1.2.0", "1.9.1", "2.0.0"], "^1.2.0")           # "1.9.1"
sort_versions(["1.10.0", "1.2.0-rc.1", "1.2.0"])                 # ["1.2.0-rc.1", "1.2.0", "1.10.0"]
```

- `Version.parse(text)` validates `MAJOR.MINOR.PATCH[-PRERELEASE][+BUILD]` and raises `ValueError` otherwise.
- `satisfies(version, range)` supports comparators, partial and wildcard versions, `^`, `~`,
  hyphen ranges and `||`, with SemVer's rule that prereleases only match when the range names a
  prerelease on the same `MAJOR.MINOR.PATCH`.
- `max_satisfying(versions, range)` returns the highest matching string, or `None`.
- `sort_versions(versions)` returns the strings sorted by precedence.

## Tests

    python -m unittest
