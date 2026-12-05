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
| `v5-20261203` | 03.12 | minisql: Convergence and after-solve spending (after% 68–74% → 37%) |
| `v6-*` | 04–05.12 | not completed: an invalid API key (401, $0 spent), then a session kill and an exhausted cost guard |
| `v7-20261205` | 05.12 | parallel helper agents: lanes = 1, 3, 6, 10 on the same task (added when finished) |

Each run folder holds `prompt.md`, `run.json` (task, arm, model, settings), `result.json` (wall time, tokens, cost,
turns), `score.json` (hidden tests), `judge.json` (blind quality score, when judged), `transcript.jsonl` (the whole
Claude Code session) and `workspace/` (the code it produced). The `run-*.ps1` scripts are the exact commands used;
`RESULTS.md` is the `arena.py report` of every folder.

Small samples (n < 5 per arm) are marked "not publishable" by the report itself: read them as directions, not proof.
