# semver

Semantic versioning for Python 3 (standard library only).

```python
from semver import Version, satisfies, max_satisfying, sort_versions

Version.parse("1.2.3-beta.2+build.7") < Version.parse("1.2.3")   # True
satisfies("1.4.0", "^1.2.3 || >=3.0.0")                          # True
max_satisfying(["1.2.0", "1.2.9", "1.3.0"], "~1.2.0")            # "1.2.9"
sort_versions(["2.0.0", "1.0.0-rc.1", "1.0.0"])                  # ['1.0.0-rc.1', '1.0.0', '2.0.0']
```

Versions follow SemVer 2.0.0. Ranges support comparators, partial versions and
wildcards, `^`, `~`, hyphen ranges, `||` unions, and the prerelease rule
(a prerelease only matches when the range names a prerelease on the same
major.minor.patch).

Run the tests with `python -m unittest` from the repository root.
