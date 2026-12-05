# semver

A standard-library-only Python 3 library for [SemVer 2.0](https://semver.org)
versions and npm-style version ranges.

```python
from semver import Version, satisfies, max_satisfying, sort_versions

Version.parse("1.2.3-beta.2+build.7") < Version.parse("1.2.3")   # True
satisfies("1.4.0", "^1.2.3 || >=3.0.0")                          # True
satisfies("1.2.4-beta", ">1.2.3")                                # False (prerelease rule)
max_satisfying(["1.2.9", "1.3.0", "junk"], "~1.2.0")             # "1.2.9"
sort_versions(["2.0.0", "1.0.0-rc.1", "1.0.0"])                  # ["1.0.0-rc.1", "1.0.0", "2.0.0"]
```

## Versions

`Version.parse(text)` accepts `MAJOR.MINOR.PATCH[-PRERELEASE][+BUILD]` and
raises `ValueError` for anything else. Ordering and equality follow SemVer
precedence; build metadata is ignored for both.

## Ranges

`satisfies(version, range)` and `max_satisfying(versions, range)` accept:

- comparators `<`, `<=`, `>`, `>=`, `=` and bare versions, which may be partial
  (`1`, `1.2`) or use wildcards (`1.x`, `1.2.*`, `*`);
- caret `^1.2.3` and tilde `~1.2.3` (full versions only);
- hyphen ranges `1.2.3 - 2.3`;
- AND by whitespace, OR by `||`; an empty range or set matches any version.

A version with a prerelease only matches a set that names a prerelease on the
same `MAJOR.MINOR.PATCH`.

## Tests

```sh
python -m unittest
```
