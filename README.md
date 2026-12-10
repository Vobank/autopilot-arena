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
| `v8-20261210-commonmark` | 10.12 | the first long task: a CommonMark 0.31.2 converter (652 spec examples), autopilot with a 3-hour deadline vs plain Claude Code, Sonnet, 3 runs each |
| `v8-20261210-failed-*` | 10.12 | two stopped attempts of v8: the author's global CLAUDE.md reached every run (`failed-claudemd-leak`), and an agent's `taskkill /IM python.exe` killed the harness (`failed-agent-killed-python`) |

Each run folder holds `prompt.md`, `run.json` (task, arm, model, settings), `result.json` (wall time, tokens, cost,
turns), `score.json` (hidden tests), `judge.json` (blind quality score, when judged), `transcript.jsonl` (the whole
Claude Code session) and `workspace/` (the code it produced). The `run-*.ps1` scripts are the exact commands used;
`RESULTS.md` is the `arena.py report` of every folder.

## v8 in short (10.12.2026)

Task `commonmark`: write a CommonMark 0.31.2 Markdown-to-HTML converter in pure Python (standard library only). Hidden
tests: the 652 examples of the spec, scored with the spec's own HTML normalisation. Same prompt for both arms; `with`
adds only `/autopilot:autopilot for 180 minutes`. Sonnet, 3 runs per arm, every run in a fresh workspace on a drive
outside the home folder. **n = 3 per arm: a direction, not proof** (the report marks it "not publishable").

| | without autopilot | with autopilot |
|---|---|---|
| hidden tests passed | 652, 650, 652 of 652 | 652, 652, 652 of 652 |
| time to stop | 4.1, 3.9, 15.0 min | 22.2, 28.7, 22.3 min |
| first "done" (first attempt to end the turn) | 4.1, 3.9, 7.0 min | 7.3, 11.8, 6.6 min |
| cost (Claude Code estimate) | $0.58, $0.59, $0.74 | $1.79, $1.94, $1.43 |
| blind judge (quality / 10) | 5, 4, 4 | 8, 8, 8 |

What it shows, honestly:

- **The hidden tests do not separate the arms.** Plain Claude Code wrote a working CommonMark converter in about four
  minutes: this task is not long for this model, which knows the reference algorithm. The hypothesis that plain
  Claude Code stops with an early "Done!" on long work is **not confirmed here** — its "done" was done.
- **Quality does.** The blind judge, who sees only the final code under a random label, gave every autopilot run 8 and
  the plain runs 4–5: autopilot's extra 15–20 minutes went into the full spec suite as tests plus fuzz and edge cases,
  a README with usage and limits, and a cleaner module split. The plain runs shipped a few smoke tests and a README that
  still said "Not implemented yet" in two of three runs.
- **Cost: about 2.7 times as much** ($1.72 against $0.64 per run on average), about three times the wall time on average.
- **The 3-hour mode was not measured.** All three autopilot runs ended after 22–29 minutes with autopilot still on:
  in headless `claude -p` a stop that the Stop hook lets through while a background reviewer runs ended the process
  (the last rounds of each `workspace/.claude/autopilot/flight.jsonl` say `why: wait`). That is an autopilot bug,
  reported as Vobank/claude-code-autopilot#24. A measurement of hours needs that fixed and a task with no well-known
  reference implementation.
- **The 30-minute snapshots stayed empty**: every run had ended before the first one. Progress over time is in the
  commits (`solve_s` in RESULTS.md: the first commit that already scored the final score: 7.5 min with, 4.9 min
  without on average).
- **Earlier results carry a caveat.** Claude Code reads `CLAUDE.md` files of every folder above the session's folder,
  so runs whose workspace sat under the home folder — every Arena run before v8 — had the author's global instructions
  (git workflow rules) in context, in both arms. The harness now refuses such a root.
- The weekly limit rose from 48% to about 53% during the measured attempt (the stop at 60% did not trip).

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
