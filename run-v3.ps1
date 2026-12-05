# Autopilot Arena v3 (02.12 night): minisql with-DIET3 x3 (rigour by size + finish pass, commit 9ad3f5f).
# Compare with v2: without $0.81/qual 0.733, with-diet2 $2.28/qual 0.833. Ledger hard stop $67+$3 <= $70.
$ErrorActionPreference = 'Stop'
$src  = Join-Path $HOME 'source\repos\claude-code-autopilot-src'
$diet = Join-Path $src 'claude-code-autopilot-idea-diet'
$base = Join-Path $src 'claude-code-autopilot-arena-base'   # main + the inilite task only
$out  = Join-Path $src 'arena-runs\v3b-20261202'

$key = [Environment]::GetEnvironmentVariable('ARENA_ANTHROPIC_API_KEY', 'User')
if (-not $key) { throw 'ARENA_ANTHROPIC_API_KEY is not set for your Windows user' }
$env:ANTHROPIC_API_KEY = $key

function Invoke-Arm($repo, $root, $task, $arm, $min = 20, $usd = 3) {
  Set-Location $repo
  git log -1 --format="  plugin from %h %s"
  if (-not (Test-Path $root)) {
    python tools/arena.py prepare $task --arm $arm --repeat 2 --root $root
    if ($LASTEXITCODE -ne 0) { throw "prepare $task $arm failed" }
  }
  $dirs = Get-ChildItem -Directory $root | Where-Object { -not (Test-Path (Join-Path $_.FullName 'result.json')) } | ForEach-Object { $_.FullName }
  if ($dirs) {
    python tools/arena.py run @dirs --model sonnet --max-budget-usd $usd --total-cap-usd 67 --hard-max-usd 70 --minutes $min --i-accept-cost
  }
  Get-ChildItem -Directory $root | ForEach-Object { python tools/arena.py score $_.FullName | Out-Null }
}

Invoke-Arm $diet (Join-Path $out 'minisql-with-diet3') 'minisql' 'with' 40 3

# Blind quality judge (sonnet, <= $0.5 per run): sees only the final code under a random label, no arm/model/run name.
$judge = Join-Path $src 'claude-code-autopilot-idea-judge'
Set-Location $judge
foreach ($r in Get-ChildItem -Directory $out) {
  $runs = Get-ChildItem $r.FullName -Directory | Where-Object { (Test-Path "$($_.FullName)\score.json") -and -not (Test-Path "$($_.FullName)\judge.json") } | ForEach-Object FullName
  if ($runs) { python tools/arena.py judge @runs --model sonnet --max-budget-usd 0.5 --total-cap-usd 67 --hard-max-usd 70 --i-accept-cost }
}
foreach ($r in Get-ChildItem -Directory $out) { Write-Host "== $($r.Name)"; python tools/arena.py report --root $r.FullName }
Remove-Item Env:ANTHROPIC_API_KEY
Write-Host 'Diet Arena finished. Tell autopilot that the Arena is done.'
