# Goal
minisql: tiny in-memory SQL engine (stdlib Python) with file persistence, per the user's spec.
# Bar
- All spec features work; check: python -m unittest discover -s tests
# Done
- Engine, parser, lexer, storage, 27 tests, README (commits 9c0b90b + fixes). Review round 1: fixed recursion, LIKE backtracking, loader validation, NaN.
# Decisions to review
- D-1: DEFAULT NULL on NOT NULL column accepted at CREATE (spec says type check only) (engine._create)
- D-2: BEGIN/ROLLBACK don't write file; COMMIT does (engine._txn)
- D-3: COALESCE needs >=1 arg; `*` in non-COUNT function is ExecutionError
# Plan
- Review round 2 done: ON clauses resolved before joins run (test added). Skipped: leading ; in execute (spec says stray ; ignored), inf in file, quadratic INSERT, DISTINCT+ORDER BY non-output expr.
- Loader now rejects NaN values (test added).
- Round 3: NaN from / and SUM/AVG now NULL; persist restores catalog on any exception. Skipped: quoted identifiers, long-chain recursion, missing-dir check, multi-connection locking.
- Autopilot switched itself off (spinning). Done after round 3: long chains, path validation, README limits. Open: quoted identifiers, quadratic INSERT, inf in file, multi-connection locking.
