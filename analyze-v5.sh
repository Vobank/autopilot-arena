#!/usr/bin/env bash
# After Arena v5: compare diet5 (Convergence exit) with v4 arms, and show whether each run exited via 'converged'.
# Free: reads files only, no API calls.  bash analyze-v5.sh
A="$(cd "$(dirname "$0")" && pwd)"
J="$A/../claude-code-autopilot-idea-judge"
for r in v4-20261203/minisql-with-diet4 v4-20261203/minisql-with-sonnetrev v5-20261203/minisql-with-diet5; do
  [ -d "$A/$r" ] || { echo "== $r: missing"; continue; }
  echo "== $r"; (cd "$J" && python tools/arena.py report --root "$A/$r" 2>&1 | tail -n 1)
done
echo; echo "== per run (v5): result present, Convergence accepted / refused, stop-file writes, judge"
for d in "$A"/v5-20261203/*/*/; do
  t="$d/transcript.jsonl"; n="$(basename "$d")"
  [ -f "$d/result.json" ] || { echo "$n: NO result.json (run did not happen)"; continue; }
  acc=$(grep -c 'Convergence accepted' "$t" 2>/dev/null); ref=$(grep -c 'converged.. stop file was NOT accepted' "$t" 2>/dev/null)
  wr=$(grep -c "converged.*autopilot/stop" "$t" 2>/dev/null); spin=$(grep -ci 'spinning\|without progress' "$t" 2>/dev/null)
  q=$(python -c "import json,sys;print(json.load(open(sys.argv[1])).get('overall'))" "$d/judge.json" 2>/dev/null)
  echo "$n: accepted=$acc refused=$ref stopfile-writes=$wr spin-mentions=$spin judge=$q"
done
