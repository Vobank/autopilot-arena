# Autopilot Arena - main run (prepared by autopilot 30.11; run it YOURSELF, the key is yours).
# What it does: 2 tasks (cron, semver) x 2 arms (with / without autopilot) x 5 repeats, on sonnet and on haiku = 40 runs.
# Money: the ledger is global (earlier spend ~$4.5 counts). Sonnet stops at $50 total, haiku at $65 total; the
#        remaining ~$15 of the $80 stay as a reserve for a re-run. Per run at most $3.
# Time:  "with" runs take up to ~20 min each (autopilot deadline), "without" a few minutes: about 5-7 hours in all.
#        Safe to stop with Ctrl+C: the tool settles the ledger; start the script again to continue (done runs are skipped
#        only if you remove their prepare lines - simplest: just tell autopilot what finished).
# Key:   taken from your Windows user variable ARENA_ANTHROPIC_API_KEY and given ONLY to this PowerShell process
#        (never saved, never printed). Your normal Claude Code sessions keep using the subscription.
$ErrorActionPreference = 'Stop'
$repo = Join-Path $HOME 'source\repos\claude-code-autopilot-src\claude-code-autopilot'
$base = Join-Path $HOME 'source\repos\claude-code-autopilot-src\arena-runs\main-20261201'

$key = [Environment]::GetEnvironmentVariable('ARENA_ANTHROPIC_API_KEY', 'User')
if (-not $key) { throw 'ARENA_ANTHROPIC_API_KEY is not set for your Windows user' }
$env:ANTHROPIC_API_KEY = $key

Set-Location $repo
git log -1 --format='Testing main at %h %s'

foreach ($model in 'sonnet', 'haiku') {
  $root = Join-Path $base $model
  if (-not (Test-Path $root)) {
    foreach ($task in 'cron', 'semver') {
      foreach ($arm in 'with', 'without') {
        python tools/arena.py prepare $task --arm $arm --repeat 5 --root $root
        if ($LASTEXITCODE -ne 0) { throw "prepare $task $arm failed" }
      }
    }
  }
  $dirs = Get-ChildItem -Directory $root | ForEach-Object { $_.FullName }
  $cap = if ($model -eq 'sonnet') { 50 } else { 65 }
  python tools/arena.py run @dirs --model $model --max-budget-usd 3 --total-cap-usd $cap --hard-max-usd 70 --minutes 20 --i-accept-cost
  foreach ($d in $dirs) { python tools/arena.py score $d }
  python tools/arena.py report --root $root
}
Remove-Item Env:ANTHROPIC_API_KEY
Write-Host 'Arena finished. Tell autopilot that the Arena is done.'
