# semver

Semantic versioning library (Python 3, standard library only).

```python
from semver import Version, satisfies, max_satisfying, sort_versions

satisfies("1.4.0", "^1.2.3 || >=3")        # True
max_satisfying(["1.0.0", "1.9.0"], "1.x")   # "1.9.0"
sort_versions(["2.0.0", "1.0.0-rc.1"])      # ["1.0.0-rc.1", "2.0.0"]
```

Note: prerelease versions never match a set that has no prerelease comparator
with the same MAJOR.MINOR.PATCH (so `*` and the empty range exclude them).

Run tests: `python -m unittest discover -s tests -t .`
