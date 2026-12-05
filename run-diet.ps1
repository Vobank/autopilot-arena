# Autopilot Arena - TOKEN DIET check (prepared by autopilot 02.12; run it YOURSELF, the key is yours).
# Question: does the token diet (branch idea/token-diet) spend fewer tokens WITHOUT losing productivity?
# Runs (sonnet only, 20 min each "with" run, at most $3 each):
#   inilite (new hard task):  without x3, with-MAIN x3 (plugin before the diet), with-DIET x3 (plugin after the diet)
#   semver  (old task):       with-DIET x3  (compared with the 01.12 main run: 5 with-runs already there)
# Money: about $12-18 (incl. ~$3 blind judge); hard stop at $45 total on the global ledger (~$27 already spent of the $80).
# Time:  about 2-3 hours. Safe to stop with Ctrl+C; tell autopilot what finished.
# Key:   your Windows user variable ARENA_ANTHROPIC_API_KEY, given ONLY to this PowerShell process.
$ErrorActionPreference = 'Stop'
$src  = Join-Path $HOME 'source\repos\claude-code-autopilot-src'
$diet = Join-Path $src 'claude-code-autopilot-idea-diet'
$base = Join-Path $src 'claude-code-autopilot-arena-base'   # main + the inilite task only
$out  = Join-Path $src 'arena-runs\diet-20261202'

$key = [Environment]::GetEnvironmentVariable('ARENA_ANTHROPIC_API_KEY', 'User')
if (-not $key) { throw 'ARENA_ANTHROPIC_API_KEY is not set for your Windows user' }
$env:ANTHROPIC_API_KEY = $key

function Invoke-Arm($repo, $root, $task, $arm) {
  Set-Location $repo
  git log -1 --format="  plugin from %h %s"
  if (-not (Test-Path $root)) {
    python tools/arena.py prepare $task --arm $arm --repeat 3 --root $root
    if ($LASTEXITCODE -ne 0) { throw "prepare $task $arm failed" }
  }
  $dirs = Get-ChildItem -Directory $root | Where-Object { -not (Test-Path (Join-Path $_.FullName 'result.json')) } | ForEach-Object { $_.FullName }
  if ($dirs) {
    python tools/arena.py run @dirs --model sonnet --max-budget-usd 3 --total-cap-usd 45 --hard-max-usd 70 --minutes 20 --i-accept-cost
  }
  Get-ChildItem -Directory $root | ForEach-Object { python tools/arena.py score $_.FullName | Out-Null }
}

Invoke-Arm $diet (Join-Path $out 'inilite-without')   'inilite' 'without'
Invoke-Arm $base (Join-Path $out 'inilite-with-main') 'inilite' 'with'
Invoke-Arm $diet (Join-Path $out 'inilite-with-diet') 'inilite' 'with'
Invoke-Arm $diet (Join-Path $out 'semver-with-diet')  'semver'  'with'

# Blind quality judge (sonnet, <= $0.5 per run): sees only the final code under a random label, no arm/model/run name.
$judge = Join-Path $src 'claude-code-autopilot-idea-judge'
Set-Location $judge
foreach ($r in Get-ChildItem -Directory $out) {
  $runs = Get-ChildItem $r.FullName -Directory | Where-Object { (Test-Path "$($_.FullName)\score.json") -and -not (Test-Path "$($_.FullName)\judge.json") } | ForEach-Object FullName
  if ($runs) { python tools/arena.py judge @runs --model sonnet --max-budget-usd 0.5 --total-cap-usd 45 --hard-max-usd 70 --i-accept-cost }
}
foreach ($r in Get-ChildItem -Directory $out) { Write-Host "== $($r.Name)"; python tools/arena.py report --root $r.FullName }
Remove-Item Env:ANTHROPIC_API_KEY
Write-Host 'Diet Arena finished. Tell autopilot that the Arena is done.'
