Run-start: autopilot-start-20261201-1200 m5xv
## Goal
semver lib per spec (stdlib Python). Gate: python -m unittest discover -s tests -t .
## Done
- Implemented Version, ranges, helpers + 30 tests, committed b4e44af.
## Plan
- Strict review round 1 running (sonnet reviewer); fix verified findings.
## Waiting for you
- No limit data file (autopilot-usage) present.
- Added tests/test_edge.py (35 tests green)
- Added pyproject.toml
- README range syntax section
- tests/test_spec_examples.py
- Review r1 fixed: ASCII-only whitespace, copy/pickle. Review-found: error-handling
Review-found: none
Review-found: error-handling
