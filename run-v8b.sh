#!/usr/bin/env bash
# Arena v8, second launcher (10.12 07:40): run-v8.sh started commonmark-with-1, but the other five were refused at the
# cost cap: the ledger still held the reservations of the first attempt's runs that were killed by hand (fixed in the
# ledger with their estimated costs). This starts those five with the same settings, then, once run-v8.sh has finished
# too, scores and judges whatever is left and prints the long report.
set -u
SRC="$HOME/source/repos/claude-code-autopilot-src"
OUT="/d/autopilot-arena/v8-20261210-commonmark"
REPO="$SRC/claude-code-autopilot-arena-cm"
TOK="$HOME/.arena-token/token.txt"
unset ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN
CLAUDE_CODE_OAUTH_TOKEN="$(tr -d '\r\n' < "$TOK")"; export CLAUDE_CODE_OAUTH_TOKEN
cd "$REPO" || exit 1
git log -1 --format="plugin and arena from %h %s"
CAP=(--total-cap-usd 360 --hard-max-usd 420)
COMMON=(--model sonnet --timeout 12600 --minutes 180 --snapshot-minutes 30 --stop-week-pct 60 --i-accept-cost)
for name in commonmark-with-2 commonmark-with-3 commonmark-without-1 commonmark-without-2 commonmark-without-3; do
  rd="$OUT/$name"; budget=60; case "$name" in *without*) budget=20 ;; esac
  [ -f "$rd/result.json" ] && continue
  echo "== start $name $(date +%H:%M:%S)"
  python tools/arena.py run "$rd" "${COMMON[@]}" "${CAP[@]}" --max-budget-usd "$budget" > "$rd.run.log" 2>&1 &
  sleep 20
done
wait
echo "== my runs ended $(date +%H:%M:%S); waiting for run-v8.sh"
until grep -q "Arena v8 finished" "$SRC/arena-runs/run-v8.log" 2>/dev/null; do sleep 60; done
for rd in "$OUT"/commonmark-*-[0-9]; do
  [ -f "$rd/result.json" ] && [ ! -f "$rd/score.json" ] && python tools/arena.py score "$rd" > /dev/null
done
for rd in "$OUT"/commonmark-*-[0-9]; do
  [ -f "$rd/score.json" ] && [ ! -f "$rd/judge.json" ] && \
    python tools/arena.py judge "$rd" --model sonnet --max-budget-usd 0.5 "${CAP[@]}" --i-accept-cost
done
python tools/arena.py report --root "$OUT" --long
unset CLAUDE_CODE_OAUTH_TOKEN
echo "Arena v8b finished $(date +%H:%M:%S)."
