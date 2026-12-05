Run-start: autopilot-start-20261127-0749 m5x9
Goal: semver library. Gates: python -m unittest discover -s tests (17 pass).
Done: Version, ranges, helpers, tests, README (commit ff6fdd3). Self-review of edge cases (wildcards, hyphen, prerelease rule, whitespace) found nothing further.
Waiting for you: no usage data file; git identity not configured (used per-command override).
Added edge tests (whitespace, hyphen, immutability); awaiting reviewer round 1.
Added max_satisfying prerelease test; reviewer round 1 still pending.
README: range syntax documented.
Added round-trip test.
Added numeric/text prerelease ordering test.
Added per-set prerelease rule test.
Added sort stability test.
Review-found: error-handling
Reviewer round 1: no spec violations; fixed ASCII-only whitespace, __delattr__.
README: empty-set and tie semantics documented.
Version constructor validates.
Reject bare string in helpers.
Added pyproject.toml.
Extended .gitignore.
README: development section.
Final sanity run of spec examples OK. Waiting for you: choose a LICENSE; git identity unset.
Added CHANGELOG.
Added hyphen-wildcard test.
Added caret-zero test.
Added tilde-prerelease test.
Added build-in-range test.
Added partial-operator test.
Added Version-object test.
