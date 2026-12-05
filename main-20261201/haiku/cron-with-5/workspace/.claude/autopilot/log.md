# Autopilot log

## Goal
Pure-stdlib Python 3 package `cronx`: Cron, next_fire, prev_fire, fires_between, CronError (ValueError subclass).
Parsing, classic day rule, macros, equality, fast search (<50 ms, years 1..9998).

## Bar
- check: python -m unittest discover -s tests -q
- Parsing of all fields, names, steps, macros, errors name the field (judged by: tests)
- Day rule (OR when both restricted) and equality semantics (tests)
- next_fire / prev_fire / fires_between correct incl. 0 0 29 2 * and never-firing exprs -> CronError
- Search fast: no minute scanning over years (tests with timing bound)

## Quality gates
- Tests: python -m unittest discover -s tests

## Plan
1. Parser + Cron class (vertical slice: parse + expand)
2. Day rule + next/prev/fires_between search via field-wise jumping
3. Tests for all groups; timing test; commit

## Done
- Status at deadline: HEAD e2e46b9, 29 tests pass, tree clean. Two strict reviews done; round 2 not nits-only, so no Convergence. Next if time: canary-free review round 3 and the missing limit data.
- Strict review round 2 (focused on b7194cc): fixed __delattr__ gap (commit e2e46b9). Rejected: fires_between must return [] for never-firing (spec says so explicitly); equality per spec day table 1-31 x weekday (spec-defined). Not a nits-only round, so no Convergence yet.
- Strict review round 1 (opus, independent): fixed day-0 row bug in equality (verified: 0 0 1-31 * 1 vs 0 0 * * * compared unequal), Cron made immutable, day-of-week/field-count messages kept, fires_between validates expr first. Rejected per spec: day-31-in-short-month equality (spec defines equality over dom 1-31 x weekday), strip() kept (spec: leading/trailing whitespace ignored). 29 tests pass.
- Fixed: OR rule with an impossible day-of-month (`0 0 31 2 MON`) was rejected as never firing; feasibility now scans every calendar day of allowed months. Regression test added. 27 tests pass.
- Parser (cronx/_parse.py), search (cronx/_search.py), exports, README. Tests: 26 pass (unittest, 0.7 s) incl. brute-force oracle and <50 ms timing. Verified: python -m unittest discover -s tests. Commit on autopilot branch.

## Decisions to review
- D-3: fires_between returns [] for never-firing expressions (spec) rather than raising — (cronx/_search.py)
- D-4: equality follows the spec's day-of-month x weekday table, so `0 0 30,31 4 *` != `0 0 30 4 *` even though they fire identically — (cronx/_parse.py)
- D-1: Search jumps by month/day/hour/minute instead of scanning; never-firing detected up front via (month, day) feasibility — (cronx/_parse.py _can_fire)
- D-2: `*/S` in day-of-week uses 0-7 then maps 7->0; identical result to 0-6 for every step — (cronx/_parse.py)

## Waiting for you
- Limit data missing (~/.claude/autopilot-usage): limit thresholds not enforced.

## Stuck
