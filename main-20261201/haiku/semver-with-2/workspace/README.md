# semver

A semantic versioning library for Python 3. Standard library only.

```python
import semver

v = semver.Version.parse("1.2.3-beta.2+build.7")
v.major, v.prerelease        # 1, ('beta', 2)
str(v)                       # '1.2.3-beta.2+build.7'
semver.Version.parse("1.2.3") > semver.Version.parse("1.2.3-rc.1")   # True

semver.satisfies("1.4.0", "^1.2.3")                   # True
semver.satisfies("2.0.0", "1.x || >=3")               # False
semver.max_satisfying(["1.0.0", "1.0.5", "2.0.0"], "~1.0.0") # '1.0.5'
semver.sort_versions(["1.10.0", "1.2.0", "1.2.0-rc.1"])      # ['1.2.0-rc.1', '1.2.0', '1.10.0']
```

## Versions

`Version.parse(text)` accepts `MAJOR.MINOR.PATCH[-PRERELEASE][+BUILD]` and raises
`ValueError` for anything else (no `v` prefix, no leading zeros, no spaces).
Ordering and `==` follow SemVer 2.0 precedence; build metadata is ignored by both,
and `hash` is consistent with `==`.

## Ranges

`satisfies(version, range)` supports:

- comparators `<`, `<=`, `>`, `>=`, `=` with full or partial versions (`1`, `1.2`,
  `1.x`, `*`);
- caret `^1.2.3` and tilde `~1.2.3`;
- hyphen ranges `1.2 - 2.3.4`;
- `||` for alternatives and whitespace for AND; an empty range matches any version.

A prerelease version only matches a set when one of the comparators written in that
set carries a prerelease on the same `MAJOR.MINOR.PATCH` (so `1.2.4-beta` does not
satisfy `>1.2.3`, but `1.2.3-beta.2` satisfies `>1.2.3-beta.1`).

## Helpers

- `max_satisfying(versions, range)` returns the highest matching string as given,
  skipping invalid strings, or `None`.
- `sort_versions(versions)` returns the strings sorted by precedence; versions that
  differ only in build metadata keep their input order.

## Development

```sh
python -m unittest discover -s tests -t .
```
