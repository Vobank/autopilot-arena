# Autopilot Arena - NEW VERSION check (prepared by autopilot 02.12 evening; the user said "do everything on the list").
# 1) inilite with-DIET2 x3: does "a deadline is an upper bound" stop the padding (76% of tokens went after the solve)?
# 2) minisql (NEW HARD task, 159 hidden tests) without x3 and with-DIET2 x3 (40 min): does autopilot score HIGHER
#    where plain Claude Code is not at 100%, and at what token cost? (the user's rule: x3 tokens needs x5 effectiveness)
# Money: about $12-20; hard stop at $64 total on the global ledger (~$43 already spent). Time: about 2-3 hours.
$ErrorActionPreference = 'Stop'
$src  = Join-Path $HOME 'source\repos\claude-code-autopilot-src'
$diet = Join-Path $src 'claude-code-autopilot-idea-diet'
$base = Join-Path $src 'claude-code-autopilot-arena-base'   # main + the inilite task only
$out  = Join-Path $src 'arena-runs\v2-20261202'

$key = [Environment]::GetEnvironmentVariable('ARENA_ANTHROPIC_API_KEY', 'User')
if (-not $key) { throw 'ARENA_ANTHROPIC_API_KEY is not set for your Windows user' }
$env:ANTHROPIC_API_KEY = $key

function Invoke-Arm($repo, $root, $task, $arm, $min = 20, $usd = 3) {
  Set-Location $repo
  git log -1 --format="  plugin from %h %s"
  if (-not (Test-Path $root)) {
    python tools/arena.py prepare $task --arm $arm --repeat 3 --root $root
    if ($LASTEXITCODE -ne 0) { throw "prepare $task $arm failed" }
  }
  $dirs = Get-ChildItem -Directory $root | Where-Object { -not (Test-Path (Join-Path $_.FullName 'result.json')) } | ForEach-Object { $_.FullName }
  if ($dirs) {
    python tools/arena.py run @dirs --model sonnet --max-budget-usd $usd --total-cap-usd 64 --hard-max-usd 70 --minutes $min --i-accept-cost
  }
  Get-ChildItem -Directory $root | ForEach-Object { python tools/arena.py score $_.FullName | Out-Null }
}

Invoke-Arm $diet (Join-Path $out 'inilite-with-diet2') 'inilite' 'with'
Invoke-Arm $diet (Join-Path $out 'minisql-without')    'minisql' 'without' 40 4
Invoke-Arm $diet (Join-Path $out 'minisql-with-diet2') 'minisql' 'with'    40 5

# Blind quality judge (sonnet, <= $0.5 per run): sees only the final code under a random label, no arm/model/run name.
$judge = Join-Path $src 'claude-code-autopilot-idea-judge'
Set-Location $judge
foreach ($r in Get-ChildItem -Directory $out) {
  $runs = Get-ChildItem $r.FullName -Directory | Where-Object { (Test-Path "$($_.FullName)\score.json") -and -not (Test-Path "$($_.FullName)\judge.json") } | ForEach-Object FullName
  if ($runs) { python tools/arena.py judge @runs --model sonnet --max-budget-usd 0.5 --total-cap-usd 64 --hard-max-usd 70 --i-accept-cost }
}
foreach ($r in Get-ChildItem -Directory $out) { Write-Host "== $($r.Name)"; python tools/arena.py report --root $r.FullName }
Remove-Item Env:ANTHROPIC_API_KEY
Write-Host 'Diet Arena finished. Tell autopilot that the Arena is done.'
