#!/usr/bin/env bash
# Autopilot Arena v8 (10.12, started on the user's word): the first LONG benchmark (issue #13).
#   Task commonmark (CommonMark 0.31.2 converter, stdlib only, 652 hidden spec examples), Sonnet, 3 runs per arm:
#   with = autopilot with a 3-hour deadline, without = plain Claude Code, same prompt, no "work longer" hint.
#   Snapshots every 30 min (score over time); stop everything when the weekly limit passes 60%.
#   All six runs at once (each in its own fresh workspace); then score, blind judge, long report.
# Subscription token from arena-token-setup.ps1 (never an API key). Arena code: branch feat/13-arena-commonmark.
# Third attempt (v8c). Attempt 2 was lost at 07:39: a reviewer agent inside commonmark-with-1 ran
# "taskkill //F //IM python.exe", which killed every Arena wrapper (they ran as python.exe). Now the Arena itself runs
# on a copy of the interpreter named arena-host.exe (D:/autopilot-arena/.host), which such a command does not match.
# It also waits for the 5-hour window to reset (11:30), so six parallel runs do not hit the window's end mid-run.
set -u
SRC="$HOME/source/repos/claude-code-autopilot-src"
# The root is on D: on purpose: a root under the home folder hands every run the user's ~/.claude/CLAUDE.md (the first
# attempt, v8-20261210-failed-claudemd-leak, was stopped for that); arena.py now refuses such a root.
OUT="/d/autopilot-arena/v8-20261210-commonmark"
REPO="$SRC/claude-code-autopilot-arena-cm"
TOK="$HOME/.arena-token/token.txt"
[ -f "$TOK" ] || { echo "no subscription token ($TOK): run arena-token-setup.ps1 first"; exit 1; }
unset ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN
CLAUDE_CODE_OAUTH_TOKEN="$(tr -d '\r\n' < "$TOK")"; export CLAUDE_CODE_OAUTH_TOKEN
HOSTPY="/d/autopilot-arena/.host/arena-host.exe"
[ -x "$HOSTPY" ] || { echo "no host interpreter $HOSTPY"; exit 1; }
START_AT="${START_AT:-1796898720}"   # 10.12.2026 11:32 local: the 5-hour window resets at 11:30
while [ "$(date +%s)" -lt "$START_AT" ]; do sleep 30; done
cd "$REPO" || exit 1
git log -1 --format="plugin and arena from %h %s"
CAP=(--total-cap-usd 360 --hard-max-usd 420)
COMMON=(--model sonnet --timeout 12600 --minutes 180 --snapshot-minutes 30 --stop-week-pct 60 --i-accept-cost)
# one root for both arms: the weekly guard's ARENA-STOP file is per root and must stop every run
if [ ! -d "$OUT" ]; then
  "$HOSTPY" tools/arena.py prepare commonmark --arm with --repeat 3 --root "$OUT" || exit 1
  "$HOSTPY" tools/arena.py prepare commonmark --arm without --repeat 3 --root "$OUT" || exit 1
fi
for arm in with without; do
  budget=60; [ "$arm" = without ] && budget=20
  for rd in "$OUT"/commonmark-$arm-[0-9]; do
    [ -f "$rd/result.json" ] && continue
    echo "== start $(basename "$rd") $(date +%H:%M:%S)"
    "$HOSTPY" tools/arena.py run "$rd" "${COMMON[@]}" "${CAP[@]}" --max-budget-usd "$budget" > "$rd.run.log" 2>&1 &
    sleep 20   # the ledger is locked per reservation; stagger the starts a little
  done
done
wait
echo "== all runs ended $(date +%H:%M:%S)"
for rd in "$OUT"/commonmark-*-[0-9]; do
  [ -f "$rd/result.json" ] && [ ! -f "$rd/score.json" ] && "$HOSTPY" tools/arena.py score "$rd" > /dev/null
done
for rd in "$OUT"/commonmark-*-[0-9]; do
  [ -f "$rd/score.json" ] && [ ! -f "$rd/judge.json" ] && \
    "$HOSTPY" tools/arena.py judge "$rd" --model sonnet --max-budget-usd 0.5 "${CAP[@]}" --i-accept-cost
done
"$HOSTPY" tools/arena.py report --root "$OUT" --long
unset CLAUDE_CODE_OAUTH_TOKEN
echo "Arena v8c finished $(date +%H:%M:%S)."
