# Arena watcher: start it YOURSELF before you go to sleep, in your own PowerShell window, and leave the window open.
#   powershell -ExecutionPolicy Bypass -File $HOME\source\repos\claude-code-autopilot-src\arena-runs\wait-and-run.ps1
# It waits (checking once a minute, at most 16 hours) until autopilot creates the file arena-runs\GO - autopilot does
# that only after the fixes the Arena must measure (sure start, flag guard) are merged into main and the full test suite
# is green. Then it runs run-main.ps1 (your key from ARENA_ANTHROPIC_API_KEY, only for that process; at most
# $65 in total including the ~$4.5 already spent; about 5-7 hours). Autopilot never sees or handles the key.
# To cancel: close this window, or create arena-runs\CANCEL.
# Log: arena-runs\wait-and-run.log
$ErrorActionPreference = 'Stop'
$dir = Join-Path $HOME 'source\repos\claude-code-autopilot-src\arena-runs'
$go = Join-Path $dir 'GO'; $cancel = Join-Path $dir 'CANCEL'; $log = Join-Path $dir 'wait-and-run.log'
function Write-Log($m) { $line = (Get-Date -Format 'dd.MM HH:mm') + ' ' + $m; Write-Host $line; Add-Content -Path $log -Value $line -Encoding UTF8 }

# Keep the PC awake while this window is open (no sleep, the display may turn off).
Add-Type -Namespace Win32 -Name Power -MemberDefinition '[DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint esFlags);'
[void][Win32.Power]::SetThreadExecutionState([uint32]'0x80000001')   # ES_CONTINUOUS | ES_SYSTEM_REQUIRED

if (Test-Path $cancel) { Remove-Item $cancel -Force }
Write-Log 'Waiting for autopilot to create arena-runs\GO (max 16 h).'
$deadline = (Get-Date).AddHours(16)
while (-not (Test-Path $go)) {
  if (Test-Path $cancel) { Write-Log 'CANCEL found - stopping.'; exit 0 }
  if ((Get-Date) -gt $deadline) { Write-Log 'No GO within 16 h - stopping without running.'; exit 0 }
  Start-Sleep -Seconds 60
}
Write-Log ('GO found: ' + (Get-Content $go -Raw).Trim())
Remove-Item $go -Force
& (Join-Path $dir 'run-main.ps1') *>&1 | Tee-Object -FilePath (Join-Path $dir 'run-main.log') -Append
Write-Log 'run-main.ps1 finished (see run-main.log).'
[void][Win32.Power]::SetThreadExecutionState([uint32]'0x80000000')   # back to normal sleep rules
