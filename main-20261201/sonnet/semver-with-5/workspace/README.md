# semver

Semantic versioning library (Python 3, standard library only).

```python
from semver import Version, satisfies, max_satisfying, sort_versions

Version.parse("1.2.3-beta.1+build") < Version.parse("1.2.3")   # True
satisfies("1.4.0", "^1.2.3 || >=3")                            # True
max_satisfying(["1.0.0", "1.9.0", "2.0.0"], "~1.0.0")          # "1.0.0"
sort_versions(["2.0.0", "1.0.0-rc.1", "1.0.0"])                # ascending
```

Run the tests: `python -m unittest discover -s tests -t .`
