# Autopilot Arena v5 (03.12): minisql x2 with diet5 = sonnet finish-pass review + verified Convergence exit (converged stop file).
#   diet4      = idea/token-diet 09a9058 (finish pass written by the main session, review on opus)
#   sonnetrev  = idea/diet-sonnet-review 1624256 (the same, review on sonnet)
# Compare with v2 without $0.81/qual 7.3, diet2 $2.28/8.3, v3 diet3 $1.68/8.0.
# 03.12 14:50 fix: cap 88 + $3 > hard max 90 refused every run; cap is 87 now and a refused run stops the script.
# Ledger: ~$64.35 spent; hard max stays $90 (v4 left $79 spent; 2 runs x $3 + judges fit) (user 03.12: "разрешаю запускать арену").
$ErrorActionPreference = 'Stop'
$src  = Join-Path $HOME 'source\repos\claude-code-autopilot-src'
$out  = Join-Path $src 'arena-runs\v5-20261203'

$key = [Environment]::GetEnvironmentVariable('ARENA_ANTHROPIC_API_KEY', 'User')
if (-not $key) { throw 'ARENA_ANTHROPIC_API_KEY is not set for your Windows user' }
$env:ANTHROPIC_API_KEY = $key

function Invoke-Arm($repo, $root, $task, $arm, $min = 40, $usd = 3) {
  Set-Location $repo
  git log -1 --format="  plugin from %h %s"
  if (-not (Test-Path $root)) {
    python tools/arena.py prepare $task --arm $arm --repeat 2 --root $root
    if ($LASTEXITCODE -ne 0) { throw "prepare $task $arm failed" }
  }
  $dirs = Get-ChildItem -Directory $root | Where-Object { -not (Test-Path (Join-Path $_.FullName 'result.json')) } | ForEach-Object { $_.FullName }
  if ($dirs) {
    python tools/arena.py run @dirs --model sonnet --max-budget-usd $usd --total-cap-usd 87 --hard-max-usd 90 --minutes $min --i-accept-cost
    if ($LASTEXITCODE -ne 0) { throw "arena run refused or failed (exit $LASTEXITCODE): nothing is judged" }
  }
  Get-ChildItem -Directory $root | ForEach-Object { python tools/arena.py score $_.FullName | Out-Null }
}

Invoke-Arm (Join-Path $src 'claude-code-autopilot-idea-diet') (Join-Path $out 'minisql-with-diet5') 'minisql' 'with'

# Blind quality judge (sonnet, <= $0.5 per run): sees only the final code under a random label.
Set-Location (Join-Path $src 'claude-code-autopilot-idea-judge')
foreach ($r in Get-ChildItem -Directory $out) {
  $runs = Get-ChildItem $r.FullName -Directory | Where-Object { (Test-Path "$($_.FullName)\score.json") -and -not (Test-Path "$($_.FullName)\judge.json") } | ForEach-Object FullName
  if ($runs) { python tools/arena.py judge @runs --model sonnet --max-budget-usd 0.5 --total-cap-usd 87 --hard-max-usd 90 --i-accept-cost }
}
foreach ($r in Get-ChildItem -Directory $out) { Write-Host "== $($r.Name)"; python tools/arena.py report --root $r.FullName }
Remove-Item Env:ANTHROPIC_API_KEY
Write-Host 'Arena v5 finished.'
