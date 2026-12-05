# semver

Semantic versioning for Python 3 (SemVer 2.0 precedence and npm-style ranges).
Standard library only. Tests: `python -m unittest discover -s tests -t .`

```python
import semver

semver.Version.parse("1.2.3-beta.2+build.7") < semver.Version.parse("1.2.3")   # True
semver.satisfies("1.2.9", "^1.2.3")                    # True
semver.satisfies("1.2.4-beta", ">1.2.3")               # False: prerelease rule
semver.max_satisfying(["1.0.0", "1.9.0", "2.0.0"], "1.x")   # "1.9.0"
semver.sort_versions(["1.0.0", "0.9.0-rc.1"])          # ["0.9.0-rc.1", "1.0.0"]
```

## Versions

`Version.parse(text)` accepts `MAJOR.MINOR.PATCH[-PRERELEASE][+BUILD]` and raises
`ValueError` for anything else. Ordering follows SemVer 2.0; build metadata is ignored
by comparisons, equality and hashing.

## Ranges

`satisfies(version, range)` and `max_satisfying(versions, range)` support:

- `||` (OR) between sets, whitespace (AND) between comparators; an empty range means any version.
- `<`, `<=`, `>`, `>=`, `=` with partial versions (`1`, `1.2`) and wildcards (`x`, `X`, `*`).
- Caret `^1.2.3` and tilde `~1.2.3` (full versions only).
- Hyphen ranges `1.2.3 - 2.3`.
- Prereleases match only when a comparator in the same set names the same
  `MAJOR.MINOR.PATCH` with a prerelease (the node-semver rule). This also applies to
  `*` and empty ranges: `satisfies("1.0.0-beta", "*")` is `False`.

## Helpers

- `max_satisfying(versions, range)` returns the highest matching string as given, skipping
  invalid strings; `None` when nothing matches. Among equal precedence the first one wins.
- `sort_versions(versions)` returns the strings sorted by precedence; equal precedence keeps input order.
