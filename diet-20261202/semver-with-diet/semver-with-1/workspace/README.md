# semver

Semantic versioning library (Python 3, standard library only).

```python
from semver import Version, satisfies, max_satisfying, sort_versions

v = Version.parse("1.2.3-beta.1+build5")   # ValueError if invalid
v.major, v.prerelease, v.build              # 1, ('beta', 1), ('build5',)
Version.parse("1.0.0+a") == Version.parse("1.0.0+b")   # True: build is ignored

satisfies("1.4.0", "^1.2.3 || >=3.0.0")     # True
satisfies("1.2.4-beta", ">1.2.3")           # False: prerelease rule
max_satisfying(["1.2.0", "1.9.1", "2.0.0"], "~1.2.0 || 1.9.x")   # "1.9.1"
sort_versions(["1.0.0", "1.0.0-rc.1", "0.9.0"])  # ['0.9.0', '1.0.0-rc.1', '1.0.0']
```

Ranges support `||`, partial versions and wildcards (`1.2`, `1.x`, `*`), operators
`< <= > >= =`, caret, tilde and hyphen ranges (`1.2 - 2.3.4`). A prerelease version
matches a comparator set only if a comparator written in that set has a prerelease
on the same `MAJOR.MINOR.PATCH`.

## Tests

`python -m unittest discover -s tests -t .`
