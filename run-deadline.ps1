# Autopilot Arena - DEADLINE FIX check (prepared by autopilot 02.12 evening).
# Question: after "a deadline is an upper bound, not a quota", does autopilot stop once the work is done
# instead of padding the 20 minutes with one-test commits (76% of tokens went after the solve)?
# Runs: inilite with-DIET x5 only (compared with diet-20261202: without / with-main / with-diet).
# Money: about $6-12; hard stop at $58 total on the global ledger (~$43 already spent of the $80).
# Time:  about 30-60 minutes. Safe to stop with Ctrl+C.
$ErrorActionPreference = 'Stop'
$src  = Join-Path $HOME 'source\repos\claude-code-autopilot-src'
$diet = Join-Path $src 'claude-code-autopilot-idea-diet'
$base = Join-Path $src 'claude-code-autopilot-arena-base'   # main + the inilite task only
$out  = Join-Path $src 'arena-runs\deadline-20261202'

$key = [Environment]::GetEnvironmentVariable('ARENA_ANTHROPIC_API_KEY', 'User')
if (-not $key) { throw 'ARENA_ANTHROPIC_API_KEY is not set for your Windows user' }
$env:ANTHROPIC_API_KEY = $key

function Invoke-Arm($repo, $root, $task, $arm) {
  Set-Location $repo
  git log -1 --format="  plugin from %h %s"
  if (-not (Test-Path $root)) {
    python tools/arena.py prepare $task --arm $arm --repeat 5 --root $root
    if ($LASTEXITCODE -ne 0) { throw "prepare $task $arm failed" }
  }
  $dirs = Get-ChildItem -Directory $root | Where-Object { -not (Test-Path (Join-Path $_.FullName 'result.json')) } | ForEach-Object { $_.FullName }
  if ($dirs) {
    python tools/arena.py run @dirs --model sonnet --max-budget-usd 3 --total-cap-usd 58 --hard-max-usd 70 --minutes 20 --i-accept-cost
  }
  Get-ChildItem -Directory $root | ForEach-Object { python tools/arena.py score $_.FullName | Out-Null }
}

Invoke-Arm $diet (Join-Path $out 'inilite-with-diet2') 'inilite' 'with'

# Blind quality judge (sonnet, <= $0.5 per run): sees only the final code under a random label, no arm/model/run name.
$judge = Join-Path $src 'claude-code-autopilot-idea-judge'
Set-Location $judge
foreach ($r in Get-ChildItem -Directory $out) {
  $runs = Get-ChildItem $r.FullName -Directory | Where-Object { (Test-Path "$($_.FullName)\score.json") -and -not (Test-Path "$($_.FullName)\judge.json") } | ForEach-Object FullName
  if ($runs) { python tools/arena.py judge @runs --model sonnet --max-budget-usd 0.5 --total-cap-usd 58 --hard-max-usd 70 --i-accept-cost }
}
foreach ($r in Get-ChildItem -Directory $out) { Write-Host "== $($r.Name)"; python tools/arena.py report --root $r.FullName }
Remove-Item Env:ANTHROPIC_API_KEY
Write-Host 'Diet Arena finished. Tell autopilot that the Arena is done.'
