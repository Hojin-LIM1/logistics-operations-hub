$ErrorActionPreference = "Stop"
$AppRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Python = Join-Path $AppRoot ".runtime\.venv\Scripts\python.exe"
if ($env:PMS_HUB_PYTHON -and (Test-Path -LiteralPath $env:PMS_HUB_PYTHON -PathType Leaf)) {
    $Python = [IO.Path]::GetFullPath($env:PMS_HUB_PYTHON)
}
$Backend = Join-Path $AppRoot "backend"
$Runtime = Join-Path $AppRoot ".runtime"
$PidFile = Join-Path $Runtime "hub.pid"
$HealthUrl = "http://127.0.0.1:8765/health/"
. (Join-Path $AppRoot "scripts\local_env.ps1")
$environment = Initialize-HubLocalEnvironment
Normalize-HubProcessPath

function Test-HubHealth {
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri $HealthUrl -TimeoutSec 2
        if ($response.StatusCode -ne 200) { return $false }
        $payload = $response.Content | ConvertFrom-Json
        return $payload.status -eq "ok" -and
            $payload.service -eq "pms-inventory-operations-hub" -and
            $payload.checks.database -eq "ok"
    }
    catch { return $false }
}

function Get-HubListenerProcessId {
    foreach ($line in (netstat.exe -ano -p tcp)) {
        if ($line -match '^\s*TCP\s+127\.0\.0\.1:8765\s+\S+\s+LISTENING\s+(\d+)\s*$') {
            return [int]$Matches[1]
        }
    }
    return 0
}

if (Test-HubHealth) {
    $listenerPid = Get-HubListenerProcessId
    if ($listenerPid -le 0) { exit 6 }
    New-Item -ItemType Directory -Path $Runtime -Force | Out-Null
    $listenerPid | Set-Content -LiteralPath $PidFile -Encoding ASCII
    exit 0
}
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { exit 2 }
& $Python -c "import waitress" 2>$null
if ($LASTEXITCODE -ne 0) { exit 5 }

New-Item -ItemType Directory -Path $Runtime, $environment.LogsRoot -Force | Out-Null
Push-Location $Backend
try {
    & $Python manage.py migrate --noinput *> (Join-Path $environment.LogsRoot "hub-migrate.log")
    if ($LASTEXITCODE -ne 0) { exit 3 }
    $process = Start-Process -FilePath $Python `
        -ArgumentList @("-m", "waitress", "--listen=127.0.0.1:8765", "--threads=1", "config.local_wsgi:application") `
        -WorkingDirectory $Backend `
        -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $environment.LogsRoot "hub.log") `
        -RedirectStandardError (Join-Path $environment.LogsRoot "hub-error.log") `
        -PassThru
}
finally { Pop-Location }

for ($index = 0; $index -lt 30; $index++) {
    if (Test-HubHealth) {
        $listenerPid = Get-HubListenerProcessId
        if ($listenerPid -le 0) { exit 6 }
        $listenerPid | Set-Content -LiteralPath $PidFile -Encoding ASCII
        exit 0
    }
    Start-Sleep -Milliseconds 500
}
try { Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue } catch { }
exit 4
