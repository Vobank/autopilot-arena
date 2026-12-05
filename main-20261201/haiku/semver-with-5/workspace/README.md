# semver

Semantic versioning (SemVer 2.0) for Python 3 with npm-style ranges. Standard library only.

```python
from semver import Version, satisfies, max_satisfying, sort_versions

Version.parse("1.2.3-beta.2+build.5") < Version.parse("1.2.3")   # True
satisfies("1.4.0", "^1.2.3 || >=3 <4")                            # True
max_satisfying(["1.0.0", "1.9.0", "2.0.0-rc.1"], "^1.0.0")        # "1.9.0"
sort_versions(["1.10.0", "1.2.0", "1.2.0-rc.1"])                  # ["1.2.0-rc.1", "1.2.0", "1.10.0"]
```

Ranges are OR-joined sets of AND-joined comparators: `<`, `<=`, `>`, `>=`, `=`, partial and wildcard
versions (`1.2`, `1.x`, `*`), caret `^`, tilde `~` and hyphen ranges (`1.2.3 - 2.3`). A prerelease
version satisfies a set only when the set names a prerelease on the same `major.minor.patch`.

Tests: `python -m unittest discover -v`
