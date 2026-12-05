Run-start: autopilot-start-20261203-0610 v7xj4n
# Goal
minisql engine per spec (stdlib Python). Gates: `python -m unittest discover -s tests -t .`
# Done
- Full implementation + 25 tests + README, committed (956a8e7). Strict review (sonnet) pending.
# Waiting for you
- No usage-limit data file; limits not enforced.
- Review round 1 fixes: recursion->SQLError, linear LIKE, load validation, keep file mode, README limits (f6b0fd8, 2e44131 + next).
- Review round 2: non-finite floats refused on save, README limits. Open (judged spec-conformant or low value): long flat expressions >~600 terms hit recursion limit; RIGHT/FULL/CROSS parse as aliases (legal identifiers per spec).
# Decisions to review
- D-1: kept per-row INSERT arity check and bare-column-only GROUP BY (literal spec reading).
