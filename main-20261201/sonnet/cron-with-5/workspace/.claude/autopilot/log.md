Run-start: autopilot-start-20261201-0931 3m9x

## Done
- cronx implemented (parser/cron/search), 16 tests green, brute-force cross-check; huge-number fix.
## Plan
- Review round 1 (reviewer subagent) running; fix confirmed findings.
## Waiting for you
- No usage-limit data file; limit thresholds not enforced.
- Added Sunday/name search tests; review round 1 still pending.
- Added Cron-object/hash dedup test (18 tests).
- Added sub-minute input test (19 tests).
- Autopilot switched off by spin guard: nothing left to do except the pending review (afe9ce4b47f6ee1b4), which never returned.
- Review round 1: fixed fires_between OverflowError near datetime.max; rejected eq finding (spec defines eq over dom x weekday combos).
