# Autopilot Arena — raw results

Every measured run of [Autopilot for Claude Code](https://github.com/Vobank/claude-code-autopilot) in its
[Arena](https://github.com/Vobank/claude-code-autopilot/tree/main/arena): the same coding task given to Claude Code
with the autopilot plugin (`with`) and without it (`without`), then scored by hidden tests and, from v2 on, by a blind
judge that sees only the final code under a random label.

Nothing here is edited for the better: failed and aborted attempts are kept (`*-failed-*`). Personal paths were
replaced with `~` and the machine name with `my-pc`; nothing else was changed.

| Folder | Date | What it measured |
|---|---|---|
| `pilot`, `diag`, `diag2` | 30.11 | first runs of the harness itself |
| `v2`, `v3`, `haiku` | 01.12 | first with/without comparisons (semver), Sonnet and Haiku |
| `main-20261201` | 01.12 | with vs without, 5 runs each, Sonnet and Haiku (cron, semver): the token cost of autopilot |
| `diet-20261202` | 02.12 | "token diet": the same work for fewer tokens (inilite, semver) |
| `v2-20261202` … `v3b-20261202` | 02.12 | minisql with and without, the diet branch rounds |
| `v4-20261203` | 03.12 | minisql: Sonnet reviewer instead of Opus |
| `v5-20261203` | 03.12 | minisql: Convergence and after-solve spending (n=2; the 68–74% → 37% after-solve share was read from the run logs by hand — the efficiency files in this folder report 0%, so do not quote it) |
| `v6-*` | 04–05.12 | not completed: an invalid API key (401, $0 spent), then a session kill and an exhausted cost guard |
| `v7-20261205` | 05–06.12 | parallel helper agents: lanes = 1, 3, 6, 10 on the same task (minisql, Sonnet, 2 runs each); `failed-killed-1517` is a lanes=10 run whose process was killed mid-run, re-run from scratch |

Each run folder holds `prompt.md`, `run.json` (task, arm, model, settings), `result.json` (wall time, tokens, cost,
turns), `score.json` (hidden tests), `judge.json` (blind quality score, when judged), `transcript.jsonl` (the whole
Claude Code session) and `workspace/` (the code it produced). The `run-*.ps1` scripts are the exact commands used;
`RESULTS.md` is the `arena.py report` of every folder.

## v7 in short

| lanes | runs | hidden tests | blind judge | wall time | tokens | helpers the model started |
|---|---|---|---|---|---|---|
| 1 | 22.0 / 13.7 min | 158, 159 of 159 | 9.0, (no score) | 17.8 min avg | 4.66M avg | 3, 1 |
| 3 | 10.6 / 25.0 min | 157, 159 | 8.0, 8.0 | 17.8 min avg | 4.67M avg | 1, 4 |
| 6 | 14.7 / 10.0 min | 157, 157 | 8.0, 8.0 | 12.4 min avg | 3.87M avg | 1, 1 |
| 10 | 19.5 / 10.1 min | 157, 158 | 8.0, 8.5 | 14.8 min avg | 4.30M avg | 2, 1 |

`lanes` only caps the helpers; the model chose how many to start (1–4), whatever the cap. The quality was the same in
every variant; what drove time and tokens was how many helpers a run actually started: the runs with 2–4 were the
slowest and costliest (19.5–25 min), the runs with one 10–14.7 min. Conclusion: on a task of this size more parallel
helpers do not pay, so autopilot keeps `lanes=3` as the default (range 1–6). The judge gave no valid score for one run
twice (`judge-error-1.json` is the first attempt).

Small samples (n < 5 per arm) are marked "not publishable" by the report itself: read them as directions, not proof.
