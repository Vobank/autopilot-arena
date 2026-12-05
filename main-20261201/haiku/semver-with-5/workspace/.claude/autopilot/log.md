# Autopilot log — semver library

## Goal
Implement the `semver` package (Python 3, standard library only): `Version`, `satisfies`,
`max_satisfying`, `sort_versions` exactly per the user's spec (20-minute run). Commit the work.
Model: Haiku 5.5 (quality is higher on Opus; noted for the user).

## Bar
- [x] B1 `Version.parse` accepts only the grammar; rejects `v` prefix, spaces, leading zeros, empty identifiers — check: `python -m unittest tests.test_version -q`
- [x] B2 Precedence per SemVer 2.0; BUILD ignored by ordering and `==`; `hash` consistent — check: `python -m unittest tests.test_version -q`
- [x] B3 `str(v)` round-trips — check: `python -m unittest tests.test_version -q`
- [x] B4 Comparators: operators, partial versions, x/X/* wildcards, invalid forms raise — check: `python -m unittest tests.test_ranges -q`
- [x] B5 Caret, tilde, hyphen ranges — check: `python -m unittest tests.test_ranges -q`
- [x] B6 OR of AND-sets; empty range/set = any — check: `python -m unittest tests.test_ranges -q`
- [x] B7 Prerelease inclusion rule — check: `python -m unittest tests.test_ranges -q`
- [x] B8 `max_satisfying` and `sort_versions` (stable, skip/raise rules) — check: `python -m unittest tests.test_helpers -q`
- [x] B9 Package exports exactly the four names — check: `python -m unittest tests.test_helpers -q`
- [ ] B10 Standard library only — judged by: review #1

## Quality gates
- tests: `python -m unittest discover -v`
- Python is `python` (3.13 here); no linter/type-checker configured (stdlib only, keep it simple).

## Architecture
- `semver/version.py` — `Version` (parse, attributes, ordering, hash, str).
- `semver/ranges.py` — range grammar: parse comparators/sets, match, prerelease rule.
- `semver/__init__.py` — public exports and the helpers `max_satisfying`, `sort_versions`.
- `tests/` — unittest modules per area.

## Estimate
20 minutes total budget; target: all bar items verified inside the deadline.

## Plan
1. [major] Version parsing, ordering, str, hash — B1–B3
2. [major] Ranges: comparators, partials, caret/tilde/hyphen, OR/AND, prerelease rule — B4–B7
3. [medium] Helpers and exports — B8–B9
4. [small] Commit; run verify-bar; report

## Done

## Decisions to review

## Waiting for you

## Stuck

Run-start: autopilot-start-20261201-1739 flag=kd3r8t
