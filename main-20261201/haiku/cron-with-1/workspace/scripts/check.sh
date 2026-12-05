#!/bin/sh
# Quality gate: compile every module, then run the test suite with warnings as errors.
set -e
cd "$(dirname "$0")/.."
python -m compileall -q cronx tests
python -W error -m unittest "$@"
