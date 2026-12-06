# Goal
minisql per spec (small project). Gate: python -m unittest discover -s tests
# Done
- Full engine, 27 tests, README committed (60723af).
# Plan
- Finish pass: strict review (sonnet, running in background) -> fix findings -> converge.
# Decisions to review
- D-1: COALESCE needs >=2 args; ROLLBACK/BEGIN do not write the file (spec ambiguous).
- Review-found: recursion guards, loader validation, LIKE perf, paren column names (all fixed, 28804da)
