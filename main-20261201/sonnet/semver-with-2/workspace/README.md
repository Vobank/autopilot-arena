# semver

Semantic versioning (SemVer 2.0) for Python 3, standard library only.

```python
from semver import Version, satisfies, max_satisfying, sort_versions

Version.parse("1.2.3-beta.1+build") < Version.parse("1.2.3")   # True
satisfies("1.4.0", "^1.2.3 || >=3")                            # True
max_satisfying(["1.2.0", "1.9.1", "2.0.0"], "~1.2.0")          # "1.2.0"
sort_versions(["1.0.0", "1.0.0-rc.1"])                         # ["1.0.0-rc.1", "1.0.0"]
```

Ranges support `||`, partial versions and wildcards, `^`, `~`, hyphen ranges
and npm-style prerelease rules. Invalid versions or ranges raise `ValueError`.

Run tests: `python -m unittest discover -s tests -t .`
