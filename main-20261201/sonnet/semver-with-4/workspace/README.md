# semver

Semantic versioning library (Python 3, standard library only).

```python
from semver import Version, satisfies, max_satisfying, sort_versions

Version.parse("1.2.3-beta.1+build") < Version.parse("1.2.3")   # True
satisfies("1.4.0", "^1.2.3 || >=3")                            # True
max_satisfying(["1.0.0", "1.5.0", "2.0.0"], "~1.0.0 || 1.5")   # "1.5.0"
sort_versions(["2.0.0", "1.0.0-rc.1"])                         # ["1.0.0-rc.1", "2.0.0"]
```

Run the tests: `python -m unittest discover -s tests -t .`

## Range syntax

Sets joined by `||`; comparators in a set joined by whitespace. Supported:
`<`, `<=`, `>`, `>=`, `=`, partial versions and wildcards (`1`, `1.2`, `1.x`, `*`),
`^` and `~` (full versions only), and hyphen ranges (`1.2.3 - 2.3`).
A prerelease version only matches a set that names a prerelease of the same
`MAJOR.MINOR.PATCH` in one of its comparators. Invalid input raises `ValueError`.
