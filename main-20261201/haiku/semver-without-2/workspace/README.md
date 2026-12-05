# semver

Semantic versioning (SemVer 2.0.0) for Python 3, standard library only.

```python
from semver import Version, max_satisfying, satisfies, sort_versions

Version.parse("1.2.3-beta.2+build.7") < Version.parse("1.2.3")   # True
satisfies("1.4.0", "^1.2.3 || >=3 <4")                           # True
max_satisfying(["1.2.0", "1.9.1", "2.0.0"], "^1.2.0")            # "1.9.1"
sort_versions(["2.0.0", "1.0.0-rc.1", "1.0.0"])                  # ["1.0.0-rc.1", "1.0.0", "2.0.0"]
```

Ranges support comparators (`<`, `<=`, `>`, `>=`, `=`), partial and wildcard versions
(`1`, `1.2`, `1.x`, `*`), caret `^`, tilde `~`, hyphen ranges (`1.2.3 - 2.3`), and `||`.
Prerelease versions only match a range when a comparator in the same set names a
prerelease on the same MAJOR.MINOR.PATCH.

Run the tests with `python -m unittest` from the repository root.
