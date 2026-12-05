# semver

A standard-library-only Python 3 implementation of [Semantic Versioning 2.0.0](https://semver.org/)
with npm-style version ranges.

```python
from semver import Version, max_satisfying, satisfies, sort_versions

Version.parse("1.2.3-beta.2+build.5") < Version.parse("1.2.3")   # True
satisfies("1.4.0", "^1.2.3 || >=3")                              # True
satisfies("1.2.3-beta.2", ">1.2.3-beta.1")                       # True (prerelease rule)
max_satisfying(["1.2.3", "1.2.9", "1.3.0"], "~1.2.3")            # "1.2.9"
sort_versions(["1.10.0", "1.2.0-rc.1", "1.2.0"])                 # ['1.2.0-rc.1', '1.2.0', '1.10.0']
```

## Versions

`Version.parse(text)` accepts `MAJOR.MINOR.PATCH[-PRERELEASE][+BUILD]` and raises `ValueError`
for anything else. Ordering follows SemVer precedence; build metadata is ignored for ordering
and equality.

## Ranges

`satisfies(version, range)` supports:

- comparators `<`, `<=`, `>`, `>=`, `=`, and partial versions (`1`, `1.2`, `1.x`, `*`)
- caret `^1.2.3` and tilde `~1.2.3` (full versions only)
- hyphen ranges `1.2.3 - 2.3`
- `||` for OR and whitespace for AND; an empty range matches any version

A prerelease version only matches a set if one of the set's own comparators names a prerelease
with the same `MAJOR.MINOR.PATCH`.

## Tests

```sh
python -m unittest discover
```
