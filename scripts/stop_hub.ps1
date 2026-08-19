$ErrorActionPreference = "Stop"
$AppRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$PidFile = Join-Path $AppRoot ".runtime\hub.pid"
if (-not (Test-Path -LiteralPath $PidFile -PathType Leaf)) { exit 0 }

$savedPid = 0
if (-not [int]::TryParse((Get-Content -LiteralPath $PidFile -Raw).Trim(), [ref]$savedPid)) { exit 2 }
$processInfo = Get-Process -Id $savedPid -ErrorAction SilentlyContinue
if (-not $processInfo) {
    Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
    exit 0
}

$ownsPort = [bool](netstat.exe -ano -p tcp | Select-String -Pattern ("^\s*TCP\s+127\.0\.0\.1:8765\s+\S+\s+LISTENING\s+" + $savedPid + "\s*$"))
$isHubService = $false
try {
    $response = Invoke-WebRequest -UseBasicParsing -Uri "http://127.0.0.1:8765/health/" -TimeoutSec 2
    $payload = $response.Content | ConvertFrom-Json
    $isHubService = $response.StatusCode -eq 200 -and $payload.service -eq "pms-inventory-operations-hub"
}
catch { }

if ($processInfo.ProcessName -match "^python(w)?$" -and $ownsPort -and $isHubService) {
    Stop-Process -Id $savedPid -ErrorAction Stop
    Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
    exit 0
}
Write-Error "저장된 PID가 PMS 재고 운영 허브와 일치하지 않아 종료하지 않았습니다."
exit 3
