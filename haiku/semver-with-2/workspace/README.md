# semver

Semantic versioning (SemVer 2.0) for Python 3, standard library only.

```python
from semver import Version, satisfies, max_satisfying, sort_versions

Version.parse("1.2.3-beta.2+build.7") < Version.parse("1.2.3")   # True
satisfies("1.4.0", "^1.2.3 || >=3 <4")                           # True
max_satisfying(["1.0.0", "1.5.0", "2.0.0"], "1.x")               # "1.5.0"
sort_versions(["2.0.0", "1.0.0-rc.1", "1.0.0"])                  # ["1.0.0-rc.1", "1.0.0", "2.0.0"]
```

- `Version.parse(text)` — strict `MAJOR.MINOR.PATCH[-PRERELEASE][+BUILD]`; raises `ValueError`.
  Ordering and `==` follow SemVer precedence and ignore build metadata.
- `satisfies(version, range)` — ranges with comparators (`<`, `<=`, `>`, `>=`, `=`), partial
  versions and wildcards (`1`, `1.2`, `1.x`), `^`, `~`, hyphen ranges, `||` for OR, and the
  SemVer prerelease rule: a prerelease only matches a set that names a prerelease on the same
  `MAJOR.MINOR.PATCH`.
- `max_satisfying(versions, range)` — highest matching string, or `None`.
- `sort_versions(versions)` — stable ascending sort by precedence.

Run the tests with `python -m unittest` from the project root.
