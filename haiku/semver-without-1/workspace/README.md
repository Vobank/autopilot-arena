# semver

A semantic versioning library for Python 3 (standard library only).

```python
import semver

v = semver.Version.parse("1.2.3-beta.2+build.7")
v.major, v.prerelease            # 1, ('beta', 2)
str(v)                           # '1.2.3-beta.2+build.7'

semver.satisfies("1.2.5", "^1.2.3")              # True
semver.satisfies("1.2.4-beta", ">1.2.3")         # False (prerelease rule)
semver.max_satisfying(["1.2.3", "1.9.0", "2.0.0"], "^1.2.3")  # '1.9.0'
semver.sort_versions(["1.10.0", "1.2.0", "1.2.0-rc.1"])       # ['1.2.0-rc.1', '1.2.0', '1.10.0']
```

## Versions

`Version.parse(text)` accepts `MAJOR.MINOR.PATCH[-PRERELEASE][+BUILD]` and raises
`ValueError` on anything else. Ordering and `==` follow SemVer 2.0 precedence;
build metadata is ignored by both.

## Ranges

`satisfies(version, range)` and `max_satisfying(versions, range)` support:

- comparators `<`, `<=`, `>`, `>=`, `=` and bare versions, with partial versions
  (`1`, `1.2`) and wildcards (`1.x`, `1.2.*`, `*`)
- caret `^1.2.3` and tilde `~1.2.3` (full versions only)
- hyphen ranges `1.2.3 - 2.3`
- AND by whitespace, OR by `||`; an empty range or set matches any version
- prereleases match only when a comparator in the same set names a prerelease
  on the same `MAJOR.MINOR.PATCH`

## Tests

```sh
python -m unittest
```
