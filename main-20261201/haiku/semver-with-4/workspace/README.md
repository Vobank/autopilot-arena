# semver

Semantic versioning for Python 3 (standard library only).

```python
from semver import Version, satisfies, max_satisfying, sort_versions

Version.parse("1.2.3-beta.2+build.7") < Version.parse("1.2.3")    # True
satisfies("1.4.0", "^1.2.3 || >=3")                               # True
max_satisfying(["1.2.0", "1.9.9", "2.0.0"], "1.x")                # "1.9.9"
sort_versions(["1.0.0", "1.0.0-rc.1", "0.9.0"])                   # ['0.9.0', '1.0.0-rc.1', '1.0.0']
```

- `Version.parse(text)` — SemVer 2.0 grammar; ordering and `==` ignore build metadata.
- `satisfies(version, range)` — npm-style ranges: comparators, partial versions and
  wildcards, `^`, `~`, hyphen ranges, `||` and the SemVer prerelease rule.
- `max_satisfying(versions, range)` — highest matching version string, or `None`.
- `sort_versions(versions)` — ascending by precedence; equal precedence keeps input order.

Invalid versions and ranges raise `ValueError`.

## Tests

    python -m unittest
