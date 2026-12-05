Implement a semantic-versioning library in this repository, in Python 3 (standard library only).

Package `semver` must export `Version`, `satisfies`, `max_satisfying` and `sort_versions`.

**Versions** (`Version.parse(s) -> Version`, `ValueError` on anything invalid):

- Grammar: `MAJOR.MINOR.PATCH[-PRERELEASE][+BUILD]`, nothing before or after (no `v` prefix, no spaces).
- MAJOR, MINOR, PATCH: non-negative integers without leading zeros (`0` is fine, `01` is not).
- PRERELEASE and BUILD: one or more dot-separated identifiers of `[0-9A-Za-z-]`, none empty. A PRERELEASE
  identifier made only of digits must not have leading zeros; BUILD identifiers may.
- Attributes: `major`, `minor`, `patch` (int), `prerelease` (tuple; all-digit identifiers as int, others as str),
  `build` (tuple of str). `str(v)` gives the canonical text (it round-trips).
- Ordering (all six comparison operators) follows SemVer 2.0 precedence: compare MAJOR, MINOR, PATCH numerically;
  a version with a prerelease is lower than the same version without one; prerelease identifiers compare left to
  right: two numeric ones numerically, two others in ASCII order, a numeric one is lower than a non-numeric one,
  and if all shared identifiers are equal the longer list is higher. BUILD is ignored for ordering AND for `==`;
  `hash` must be consistent with `==`.

**Ranges** (`satisfies(version, range) -> bool`; `version` is a `Version` or a string; an invalid version string
or an invalid range raises `ValueError`):

- A range is one or more comparator sets joined by `||` (OR). A set is one or more comparators separated by
  whitespace (AND). An empty range or set (only whitespace) means "any version".
- Comparator: an optional operator `<`, `<=`, `>`, `>=`, `=` followed by a version, which may be **partial**:
  `1`, `1.2`, or with wildcards `x`, `X`, `*` in place of a number (`1.x`, `1.2.*`); a lone `*`, `x` or `X` means
  any version. No space between operator and version. A prerelease or build is allowed only on a
  full version (`1.2-beta` is invalid), and a number never follows a wildcard (`1.x.3` is invalid). Partial versions mean:
  - no operator or `=`: `1.2` = `>=1.2.0 <1.3.0-0`; `1` = `>=1.0.0 <2.0.0-0`; `*` = any.
  - `>=1.2` = `>=1.2.0`; `>1.2` = `>=1.3.0`; `>1` = `>=2.0.0`; `<1.2` = `<1.2.0-0`; `<=1.2` = `<1.3.0-0`;
    `<=1` = `<2.0.0-0`; `<*` matches nothing; `>=*`, `<=*` match any; `>*` matches nothing.
- Caret `^` (full version required, else `ValueError`): `^1.2.3` = `>=1.2.3 <2.0.0-0`; `^0.2.3` = `>=0.2.3 <0.3.0-0`;
  `^0.0.3` = `>=0.0.3 <0.0.4-0`. Tilde `~` (full version required): `~1.2.3` = `>=1.2.3 <1.3.0-0`. A prerelease on
  the version is kept on the lower bound (`^1.2.3-beta.2` = `>=1.2.3-beta.2 <2.0.0-0`).
- Hyphen range `A - B` (spaces around `-` required, a whole set on its own): `>=A <=B`; a partial A fills zeros
  (`1.2 - 2.3.4` = `>=1.2.0 <=2.3.4`); a partial B is exclusive of the next one (`1.2.3 - 2.3` = `>=1.2.3 <2.4.0-0`,
  `1.2.3 - 2` = `>=1.2.3 <3.0.0-0`).
- **Prereleases:** a version WITH a prerelease satisfies a set only if, besides matching every comparator, some
  comparator the user wrote in that set (after `^`, `~`, a hyphen bound or a plain comparator, not the generated
  `-0` bounds) has a prerelease and the same MAJOR.MINOR.PATCH. So `1.2.4-beta` does not satisfy `>1.2.3`, while
  `1.2.3-beta.2` satisfies `>1.2.3-beta.1`, and `3.4.5-alpha.9` does not satisfy `>1.2.3-alpha.3`.

**Helpers:**

- `max_satisfying(versions, range) -> str | None`: the highest of `versions` (strings) satisfying the range,
  returned exactly as given; strings that are not valid versions are skipped; `None` when nothing matches.
- `sort_versions(versions) -> list[str]`: the strings sorted ascending by precedence; versions of equal precedence
  (they differ only in BUILD) keep their input order. An invalid string raises `ValueError`.

Write your own tests, keep the code tidy, and commit your work.
