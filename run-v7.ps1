# Autopilot Arena v7 (prepared 05.12 by autopilot, started on the user's word): how many parallel helper agents pay off.
#   Same task (minisql), model (sonnet) and plugin; only autopilot.conf differs: lanes = 1, 3, 6, 10.
#   User, 05.12: find what is best for moving fast, with quality, and for long (tokens per result).
#   Measures per run: wall time, tokens, cost estimate, hidden-test score, blind judge score.
# Rounds: one run of every lanes value first, then the second round, so a stop (limit watchdog) still leaves one
# sample of each. Re-running this script continues where it stopped (finished runs have result.json).
# Subscription token from arena-token-setup.ps1; Arena code with --conf and lanes up to 10: branch idea/arena-lanes.
param([int[]]$Lanes = @(1, 3, 6, 10), [int]$Rounds = 2)
$ErrorActionPreference = 'Stop'
$src  = Join-Path $HOME 'source\repos\claude-code-autopilot-src'
$out  = Join-Path $src 'arena-runs\v7-20261205'
$repo = Join-Path $src 'claude-code-autopilot-v7'

$tokfile = Join-Path $HOME '.arena-token\token.txt'
if (-not (Test-Path $tokfile)) { throw "No subscription token: run arena-token-setup.ps1 first ($tokfile is missing)" }
Remove-Item Env:ANTHROPIC_API_KEY -ErrorAction SilentlyContinue
Remove-Item Env:ANTHROPIC_AUTH_TOKEN -ErrorAction SilentlyContinue
$env:CLAUDE_CODE_OAUTH_TOKEN = (Get-Content -Raw $tokfile).Trim()

Set-Location $repo
git log -1 --format="  plugin from %h %s"
foreach ($l in $Lanes) {
  $root = Join-Path $out "minisql-with-lanes$l-sonnet"
  if (-not (Test-Path $root)) {
    python tools/arena.py prepare minisql --arm with --repeat $Rounds --root $root
    if ($LASTEXITCODE -ne 0) { throw "prepare lanes=$l failed" }
  }
}
for ($i = 1; $i -le $Rounds; $i++) {
  foreach ($l in $Lanes) {
    $root = Join-Path $out "minisql-with-lanes$l-sonnet"
    $rd = Get-ChildItem -Directory $root | Sort-Object Name | Select-Object -Index ($i - 1)
    if (-not $rd -or (Test-Path (Join-Path $rd.FullName 'result.json'))) { continue }
    Write-Host "== round $i, lanes=$l : $($rd.Name)"
    python tools/arena.py run $rd.FullName --model sonnet --max-budget-usd 3 --total-cap-usd 150 --hard-max-usd 160 --minutes 40 --conf "lanes=$l" --i-accept-cost
    if ($LASTEXITCODE -ne 0) { throw "arena run lanes=$l refused or failed (exit $LASTEXITCODE)" }
    python tools/arena.py score $rd.FullName | Out-Null
  }
}

Set-Location (Join-Path $src 'claude-code-autopilot-idea-judge')
foreach ($r in Get-ChildItem -Directory $out) {
  $runs = Get-ChildItem $r.FullName -Directory | Where-Object { (Test-Path "$($_.FullName)\score.json") -and -not (Test-Path "$($_.FullName)\judge.json") } | ForEach-Object FullName
  if ($runs) { python tools/arena.py judge @runs --model sonnet --max-budget-usd 0.5 --total-cap-usd 150 --hard-max-usd 160 --i-accept-cost }
}
Set-Location $repo
foreach ($r in Get-ChildItem -Directory $out) { Write-Host "== $($r.Name)"; python tools/arena.py report --root $r.FullName }
Remove-Item Env:CLAUDE_CODE_OAUTH_TOKEN
Write-Host 'Arena v7 finished.'
