# semver

A standard-library-only semantic versioning library for Python 3.

```python
from semver import Version, satisfies, max_satisfying, sort_versions

v = Version.parse("1.2.3-beta.2+build.7")
v.major, v.prerelease, v.build      # 1, ('beta', 2), ('build', '7')
Version.parse("1.2.3-beta.10") > Version.parse("1.2.3-beta.9")   # True

satisfies("1.4.0", "^1.2.3")                 # True
satisfies("2.0.0", ">=1.0.0 <2.0.0 || 3.x")  # False
satisfies("1.2.4-beta", ">1.2.3")            # False: prereleases need a matching anchor

max_satisfying(["1.0.0", "1.5.0", "2.0.0"], "1.x")   # '1.5.0'
sort_versions(["1.0.0", "1.0.0-rc.1", "0.9.0"])       # ['0.9.0', '1.0.0-rc.1', '1.0.0']
```

- `Version.parse` implements SemVer 2.0 grammar and precedence; build metadata is ignored for ordering and equality.
- `satisfies` supports comparators (`<`, `<=`, `>`, `>=`, `=`), partial versions and wildcards (`1`, `1.2`, `1.x`),
  caret `^`, tilde `~`, hyphen ranges `A - B`, and `||` unions.
- A prerelease version only matches a set when a comparator written in that set has a prerelease with the same
  MAJOR.MINOR.PATCH.

Run the tests with `python -m unittest` from the repository root.
