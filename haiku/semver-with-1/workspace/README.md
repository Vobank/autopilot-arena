# semver

A semantic versioning library for Python 3, standard library only.

```python
from semver import Version, satisfies, max_satisfying, sort_versions

Version.parse("1.2.3-beta.2+build.5") < Version.parse("1.2.3")   # True
satisfies("1.4.0", "^1.2.3 || >=3 <4")                           # True
max_satisfying(["1.2.0", "1.9.9", "2.0.0", "junk"], "1.x")       # "1.9.9"
sort_versions(["2.0.0", "1.0.0-rc.1", "1.0.0"])                  # ['1.0.0-rc.1', '1.0.0', '2.0.0']
```

- `Version.parse(text)` — strict `MAJOR.MINOR.PATCH[-PRERELEASE][+BUILD]`; `ValueError` if invalid.
  Ordering follows SemVer 2.0 precedence; build metadata is ignored by `==`, ordering and `hash`.
- `satisfies(version, range)` — npm-style ranges: `||` (OR), whitespace (AND), operators
  `< <= > >= =`, partial versions and wildcards (`1`, `1.2`, `1.x`, `*`), `^`, `~`, and hyphen ranges `A - B`.
  An empty range means any version.
  A version with a prerelease matches only when a comparator in the same set names a prerelease
  with the same `MAJOR.MINOR.PATCH`.
- `max_satisfying(versions, range)` — the highest matching string, or `None`; invalid strings are skipped.
- `sort_versions(versions)` — ascending by precedence; equal-precedence versions keep input order.

## Tests

```sh
python -m unittest discover -s tests -t .
```
