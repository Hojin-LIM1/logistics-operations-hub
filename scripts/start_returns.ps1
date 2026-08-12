$ErrorActionPreference = "Stop"
$AppRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Python = Join-Path $AppRoot ".runtime\.venv\Scripts\python.exe"
if ($env:LOGISTICS_PYTHON -and (Test-Path -LiteralPath $env:LOGISTICS_PYTHON -PathType Leaf)) {
    $Python = [IO.Path]::GetFullPath($env:LOGISTICS_PYTHON)
}
$Returns = Join-Path $AppRoot "modules\returns"
$Runtime = Join-Path $AppRoot ".runtime"
$PidFile = Join-Path $Runtime "returns.pid"
$HealthUrl = "http://127.0.0.1:8765/health/"
. (Join-Path $AppRoot "scripts\local_env.ps1")
$LocalEnvironment = Initialize-LogisticsLocalEnvironment
Normalize-LogisticsProcessPath
$Logs = $LocalEnvironment.LogsRoot

function Test-Health {
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri $HealthUrl -TimeoutSec 1
        return $response.StatusCode -eq 200
    }
    catch { return $false }
}

function Get-ReturnsListenerProcessId {
    foreach ($line in (netstat.exe -ano -p tcp)) {
        if ($line -match '^\s*TCP\s+127\.0\.0\.1:8765\s+\S+\s+LISTENING\s+(\d+)\s*$') {
            return [int]$Matches[1]
        }
    }
    return 0
}

if (Test-Health) {
    $serverProcessId = Get-ReturnsListenerProcessId
    if ($serverProcessId -le 0) { exit 6 }
    New-Item -ItemType Directory -Path $Runtime -Force | Out-Null
    $serverProcessId | Set-Content -LiteralPath $PidFile -Encoding ASCII
    exit 0
}
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) { exit 2 }
& $Python -c "import waitress" 2>$null
if ($LASTEXITCODE -ne 0) { exit 5 }

New-Item -ItemType Directory -Path $Runtime, $Logs -Force | Out-Null

Push-Location $Returns
try {
    & $Python manage.py migrate --noinput *> (Join-Path $Logs "returns-migrate.log")
    if ($LASTEXITCODE -ne 0) { exit 3 }

    $process = Start-Process -FilePath $Python `
        -ArgumentList @("-m", "waitress", "--listen=127.0.0.1:8765", "--threads=1", "config.local_wsgi:application") `
        -WorkingDirectory $Returns `
        -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $Logs "returns.log") `
        -RedirectStandardError (Join-Path $Logs "returns-error.log") `
        -PassThru
}
finally { Pop-Location }

for ($index = 0; $index -lt 30; $index++) {
    if (Test-Health) {
        $serverProcessId = Get-ReturnsListenerProcessId
        if ($serverProcessId -le 0) { exit 6 }
        $serverProcessId | Set-Content -LiteralPath $PidFile -Encoding ASCII
        exit 0
    }
    Start-Sleep -Milliseconds 500
}
try { Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue } catch { }
exit 4
