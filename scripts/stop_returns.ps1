$ErrorActionPreference = "Stop"
$AppRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$PidFile = Join-Path $AppRoot ".runtime\returns.pid"

if (-not (Test-Path -LiteralPath $PidFile -PathType Leaf)) { exit 0 }
$savedPid = 0
if (-not [int]::TryParse((Get-Content -LiteralPath $PidFile -Raw).Trim(), [ref]$savedPid)) { exit 2 }

$processInfo = Get-Process -Id $savedPid -ErrorAction SilentlyContinue
if (-not $processInfo) {
    Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
    exit 0
}

$ownsPort = [bool](netstat.exe -ano -p tcp | Select-String -Pattern ("^\s*TCP\s+127\.0\.0\.1:8765\s+\S+\s+LISTENING\s+" + $savedPid + "\s*$"))
$isReturnsService = $false
try {
    $health = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:8765/health/" -TimeoutSec 2
    $isReturnsService = $health.StatusCode -eq 200 -and $health.Content -match 'return-automation-backend'
}
catch { }

if ($processInfo.ProcessName -match "^python(w)?$" -and $ownsPort -and $isReturnsService) {
    Stop-Process -Id $savedPid -ErrorAction Stop
    Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
    exit 0
}
Write-Error "저장된 PID가 반품 서버 프로세스와 일치하지 않아 종료하지 않았습니다."
exit 3
