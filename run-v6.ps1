# Autopilot Arena v6 (prepared 04.12 by autopilot; started by the user, or by autopilot on the user's word):
#   main 326269c+ = SKILL.md half as long (33.8 -> 16.9 KB), Convergence only for the exact verdict "nits only",
#   natural switch-off phrases, 45 s signing timeout. minisql x2 on sonnet and x2 on haiku.
# Measures: E2 (start context: v5 had 48k vs 29k bare), E5 (idle Stop-hook returns), E6 (reviewer vs main work, now
#   also on haiku), after% and $/run against v5 (sonnet: $2.11, after 37%, judge 8.5) and v2 without ($0.81, 7.3).
# Ledger: about $70 of the $90 hard maximum spent after v5; this needs at most 2x$3 + 2x$2 + 4x$0.5 = $12.
$ErrorActionPreference = 'Stop'
$src  = Join-Path $HOME 'source\repos\claude-code-autopilot-src'
$out  = Join-Path $src 'arena-runs\v6-20261204'

# 05.12: on the user's subscription, not an API key (user: "запускай арену с подписки, не с апи ключа").
# The token comes from arena-token-setup.ps1 (claude setup-token, saved to ~/.arena-token/token.txt, user-only ACL).
# Runs keep the empty temporary config (no own plugins/settings/memory), and count against the plan's limits.
$tokfile = Join-Path $HOME '.arena-token\token.txt'
if (-not (Test-Path $tokfile)) { throw "No subscription token: run arena-token-setup.ps1 first ($tokfile is missing)" }
$tok = (Get-Content -Raw $tokfile).Trim()
Remove-Item Env:ANTHROPIC_API_KEY -ErrorAction SilentlyContinue      # a key would win over the subscription token
Remove-Item Env:ANTHROPIC_AUTH_TOKEN -ErrorAction SilentlyContinue
$env:CLAUDE_CODE_OAUTH_TOKEN = $tok

# Preflight: one tiny request through Claude Code itself with an empty config, so a bad token stops everything here.
$pre = Join-Path $env:TEMP ('arena-preflight-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory $pre | Out-Null
$env:CLAUDE_CONFIG_DIR = $pre
$eap = $ErrorActionPreference; $ErrorActionPreference = 'Continue'   # PS 5.1: stderr of a native exe must not throw
try {
  $ans = & claude -p 'Reply with the single word OK' --model haiku --max-turns 1 2>&1 | Out-String
  $rc = $LASTEXITCODE
} finally {
  $ErrorActionPreference = $eap
  Remove-Item Env:CLAUDE_CONFIG_DIR
  Remove-Item -Recurse -Force $pre -ErrorAction SilentlyContinue
}
if ($rc -ne 0 -or $ans -notmatch 'OK') {
  Remove-Item Env:CLAUDE_CODE_OAUTH_TOKEN
  throw "The subscription token does not work (exit $rc): $($ans.Trim()). Run arena-token-setup.ps1 again."
}
Write-Host 'Subscription token OK'

function Invoke-Arm($repo, $root, $task, $arm, $model, $usd, $min = 40) {
  Set-Location $repo
  git log -1 --format="  plugin from %h %s"
  if (-not (Test-Path $root)) {
    python tools/arena.py prepare $task --arm $arm --repeat 2 --root $root
    if ($LASTEXITCODE -ne 0) { throw "prepare $task $arm failed" }
  }
  $dirs = Get-ChildItem -Directory $root | Where-Object { -not (Test-Path (Join-Path $_.FullName 'result.json')) } | ForEach-Object { $_.FullName }
  if ($dirs) {
    python tools/arena.py run @dirs --model $model --max-budget-usd $usd --total-cap-usd 87 --hard-max-usd 90 --minutes $min --i-accept-cost
    if ($LASTEXITCODE -ne 0) { throw "arena run refused or failed (exit $LASTEXITCODE): nothing is judged" }
  }
  Get-ChildItem -Directory $root | ForEach-Object { python tools/arena.py score $_.FullName | Out-Null }
}

$main = Join-Path $src 'claude-code-autopilot'
Invoke-Arm $main (Join-Path $out 'minisql-with-main6-sonnet') 'minisql' 'with' 'sonnet' 3
Invoke-Arm $main (Join-Path $out 'minisql-with-main6-haiku')  'minisql' 'with' 'haiku'  2

# Blind quality judge (sonnet, <= $0.5 per run): sees only the final code under a random label.
Set-Location (Join-Path $src 'claude-code-autopilot-idea-judge')
foreach ($r in Get-ChildItem -Directory $out) {
  $runs = Get-ChildItem $r.FullName -Directory | Where-Object { (Test-Path "$($_.FullName)\score.json") -and -not (Test-Path "$($_.FullName)\judge.json") } | ForEach-Object FullName
  if ($runs) { python tools/arena.py judge @runs --model sonnet --max-budget-usd 0.5 --total-cap-usd 87 --hard-max-usd 90 --i-accept-cost }
}
foreach ($r in Get-ChildItem -Directory $out) { Write-Host "== $($r.Name)"; python tools/arena.py report --root $r.FullName }
Remove-Item Env:CLAUDE_CODE_OAUTH_TOKEN
Write-Host 'Arena v6 finished. Free analysis afterwards: ask autopilot to compare v6 with v5.'
