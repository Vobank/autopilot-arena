# semver

Semantic versioning (SemVer 2.0) for Python 3, standard library only.

```python
from semver import Version, satisfies, max_satisfying, sort_versions

Version.parse("1.2.3-beta.2+build.7") < Version.parse("1.2.3")    # True
satisfies("1.2.5", "^1.2.3 || >=3")                               # True
satisfies("1.2.4-beta", ">1.2.3")                                 # False (prerelease rule)
max_satisfying(["1.2.0", "1.9.1", "2.0.0"], "^1.2.0")             # "1.9.1"
sort_versions(["1.0.0", "1.0.0-rc.1", "0.9.9"])                   # ["0.9.9", "1.0.0-rc.1", "1.0.0"]
```

- `Version.parse(text)` — strict `MAJOR.MINOR.PATCH[-PRERELEASE][+BUILD]`; raises `ValueError`.
  Ordering and `==` follow SemVer precedence and ignore BUILD.
- `satisfies(version, range)` — npm-style ranges: comparators (`<`, `<=`, `>`, `>=`, `=`), partial
  versions and wildcards (`1.2`, `1.x`, `*`), caret `^`, tilde `~`, hyphen `A - B`, and `||` for OR.
  A version with a prerelease matches only when a comparator in the same set names a prerelease
  on the same MAJOR.MINOR.PATCH.
- `max_satisfying(versions, range)` — the highest matching string, or `None`.
- `sort_versions(versions)` — the strings sorted by precedence (stable for BUILD-only differences).

## Tests

    python -m unittest discover -s tests -t .
