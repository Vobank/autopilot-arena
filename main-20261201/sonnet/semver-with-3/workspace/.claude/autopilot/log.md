# Autopilot log
Run-start: autopilot-start-20261201-0949 v6b1xq

## Done
- semver package + 24 tests, committed; edge-case tests added (wildcards, hyphen wildcards, zero versions, immutability); fuzz checks of sort/roundtrip/caret-tilde equivalence passed.
- Strict review round 1 requested (pending).

## Decisions to review
- D-1: prerelease versions never match `*`/empty range (literal reading of spec).
- D-2: max_satisfying returns first of equal-precedence ties.
- Tidied a vacuous assertion in EdgeTests.test_wildcard_forms (now asserts each wildcard form).
- Review round 1: one minor (copy/pickle of Version) fixed + del guard; rest nits. Only one review done, so convergence not formally confirmed.
