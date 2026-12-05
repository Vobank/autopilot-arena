# semver

Semantic versioning (SemVer 2.0) library, Python 3, standard library only.

```python
from semver import Version, satisfies, max_satisfying, sort_versions

Version.parse("1.2.3-beta.1+build5") < Version.parse("1.2.3")   # True
satisfies("1.4.0", "^1.2.3 || >=3 <4")                            # True
max_satisfying(["1.0.0", "1.5.0", "2.0.0"], "~1.0.0 || 1.5")      # "1.5.0"
sort_versions(["1.0.0", "1.0.0-rc.1", "0.9.0"])
```

Supported ranges: `||` OR-sets, whitespace AND, operators `< <= > >= =`, partial
versions and wildcards (`1.2`, `1.x`, `*`), `^`, `~` and hyphen ranges. Prerelease
versions only match a set that names a prerelease of the same `MAJOR.MINOR.PATCH`.

Layout: `semver/version.py` (Version), `semver/ranges.py` (ranges and helpers).

Tests: `python -m unittest discover -s tests`
