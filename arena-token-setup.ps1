# Арена с подписки: один раз сохранить токен подписки Claude (вместо ключа API).
# Запуск в PowerShell:
#   Get-Content -Raw "$HOME\source\repos\claude-code-autopilot-src\arena-runs\arena-token-setup.ps1" | Invoke-Expression
# 1) Скрипт запускает "claude setup-token": откроется браузер, войдите тем же аккаунтом, что и в Claude Code.
#    В окне появится длинный токен (sk-ant-oat...). Выделите его мышью и скопируйте (Ctrl+C или правый клик).
# 2) Нажмите Enter: скрипт сам берёт токен из буфера обмена (вставлять ничего не надо), сохраняет его в
#    C:\Users\<вы>\.arena-token\token.txt (доступ только у вас и SYSTEM) и очищает буфер обмена.
# Токен не попадает ни в переменные среды, ни в историю PowerShell. Удалить: удалите папку .arena-token.
$ErrorActionPreference = 'Stop'
$dir  = Join-Path $HOME '.arena-token'
$file = Join-Path $dir 'token.txt'
Write-Host 'Шаг 1: claude setup-token (откроется браузер)...' -ForegroundColor Cyan
& claude setup-token
Write-Host ''
Write-Host 'Шаг 2: выделите токен sk-ant-oat... мышью и скопируйте (Ctrl+C или правый клик).' -ForegroundColor Cyan
Write-Host '        Если он перенесён на две строки, выделите обе - лишние переносы скрипт уберёт.'
$tok = $null
for ($i = 0; $i -lt 3 -and -not $tok; $i++) {
    Read-Host 'Скопировали? Нажмите Enter (ничего вставлять не нужно)' | Out-Null
    $clip = [string](Get-Clipboard -Raw)
    # the token on one line first; only if it was wrapped onto two lines, join the lines
    if ($clip -match 'sk-ant-oat01-[A-Za-z0-9_-]{80,}') { $tok = $Matches[0] }
    elseif (($clip -replace '\s', '') -match 'sk-ant-oat01-[A-Za-z0-9_-]{80,}') { $tok = $Matches[0] }
    else { Write-Host 'В буфере обмена нет токена sk-ant-oat01-... Скопируйте его ещё раз.' -ForegroundColor Yellow }
}
if (-not $tok) { Read-Host 'Токен не найден, ничего не сохранено. Enter - закрыть'; return }
New-Item -ItemType Directory -Force $dir | Out-Null
& icacls.exe $dir /inheritance:r /grant:r "${env:USERNAME}:(OI)(CI)F" "*S-1-5-18:(OI)(CI)F" | Out-Null
[IO.File]::WriteAllText($file, $tok)
Set-Clipboard -Value ' '
$tok = $null; $clip = $null
Write-Host "Сохранено: $file (доступ только у вас). Буфер обмена очищен." -ForegroundColor Green
Write-Host 'Теперь скажите автопилоту "запусти арену".'
Read-Host 'Enter - закрыть' | Out-Null
