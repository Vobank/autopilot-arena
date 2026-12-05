Run-start: autopilot-start-20261201-1026 flag=ht8rvz

# Autopilot log — cronx

## Goal
Pure-stdlib Python 3 cron library `cronx`: Cron, next_fire, prev_fire, fires_between, CronError (ValueError).
Spec: the task text of this run (naive datetimes, minute resolution, classic day rule, Gregorian 400-year cycle).

## Bar
- check: python -m unittest discover -s tests   (all parsing, matching, equality, search tests green)
- check: python -c "import cronx"                (package imports, exports present)
- judged by: review #1 (spec conformance, edge cases, performance < 50 ms)

## Quality gates
- python -m unittest discover -s tests

## Architecture
- cronx/_cron.py: CronError, Cron (parse, expand, day rule, equality, forward/backward minute search).
- cronx/__init__.py: public functions next_fire / prev_fire / fires_between.
- Search: field-skipping with bisect; feasibility precheck (400-year calendar cycle) so impossible
  expressions raise CronError at once; defensive step cap.

## Plan
1. [major] Parser + expansion + Cron equality/hash/str.
2. [major] Search: next/prev/between, impossible detection, range overflow.
3. [medium] Unit tests for every spec clause; performance test.
4. [small] README usage, commit.

## Done
- [verified] tests for tab-separated fields and non-string input (CronError). 37 cases pass.
- [verified] pyproject.toml (setuptools, requires-python >=3.9, package cronx). TOML parsed with tomllib; wheel build NOT run (setuptools not installed, not installing globally) — Waiting for you: run `pip wheel .` in a venv.
- [verified] randomized cross-check: 120 random valid expressions, fires_between/next_fire/prev_fire agree with a brute-force minute scan (script kept outside the repo).
- [verified] tests pin D-1 (SUN as range end = 7: MON-SUN, FRI-SUN). 35 cases pass. Strict review (agent in background) still running at this point.
- [verified] cronx package: parser, expansion, day rule, equality/hash, next/prev/fires_between, feasibility check, bounded search. 34 unittest cases pass (`python -m unittest discover -s tests`). Worst search measured 0.14 ms; impossible expressions raise CronError in < 1 ms.
- [verified] README usage + syntax notes.

## Decisions to review
- D-1: `SUN` as the END of a range in the day-of-week field counts as 7 (so `MON-SUN` = Mon..Sun), since the spec makes `5-7` Sunday — why: the spec's stated range end for Sunday; `SUN-SAT` unchanged. (cronx/_cron.py)
- D-2: `*/S` in day-of-week steps over 0-7 (so `*/2` = 0,2,4,6), following "N/S means N-<field max>/S" — why: literal reading of the spec. (cronx/_cron.py)
- D-3: Non-string input raises CronError (not TypeError) — why: spec says CronError on anything invalid. (cronx/_cron.py)
- D-4: Search gives up with CronError after 1,000,000 loop steps as a safety net; never reached for valid expressions in tests. (cronx/_cron.py)

## Waiting for you
(nothing)

## Stuck
- Autopilot switched OFF by the spin guard after repeated stop attempts with no progress. Blocker: the strict review (autopilot:reviewer, agent a55396b696b28aa14) was still running with no report; its findings are not verified or applied. Needed: rerun the review or accept current state.
- Wheel build not run: setuptools not installed; run `pip wheel .` in a venv.
- Limit data missing (~/.claude/autopilot-usage): limit thresholds were not enforced.
