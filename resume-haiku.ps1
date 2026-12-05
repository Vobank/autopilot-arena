# Resume the main-20261201 haiku arm: only the run folders that have no result.json yet (the runner stopped after
# semver-with-3 on 01.12 12:11). Same limits as run-main.ps1. The key is read here and never printed.
$ErrorActionPreference = 'Stop'
$repo = Join-Path $HOME 'source\repos\claude-code-autopilot-src\claude-code-autopilot'
$root = Join-Path $HOME 'source\repos\claude-code-autopilot-src\arena-runs\main-20261201\haiku'
$key = [Environment]::GetEnvironmentVariable('ARENA_ANTHROPIC_API_KEY', 'User')
if (-not $key) { throw 'ARENA_ANTHROPIC_API_KEY is not set for your Windows user' }
$env:ANTHROPIC_API_KEY = $key
Set-Location $repo
try {
  $pending = Get-ChildItem -Directory $root | Where-Object { -not (Test-Path (Join-Path $_.FullName 'result.json')) } | ForEach-Object { $_.FullName }
  Write-Host ("pending: " + $pending.Count)
  if ($pending.Count -gt 0) {
    python tools/arena.py run @pending --model haiku --max-budget-usd 3 --total-cap-usd 65 --hard-max-usd 70 --minutes 20 --i-accept-cost
  }
  foreach ($d in (Get-ChildItem -Directory $root | ForEach-Object { $_.FullName })) { python tools/arena.py score $d | Out-Null }
  python tools/arena.py report --root $root
} finally {
  Remove-Item Env:ANTHROPIC_API_KEY -ErrorAction SilentlyContinue
}
Write-Host 'Haiku resume finished.'
