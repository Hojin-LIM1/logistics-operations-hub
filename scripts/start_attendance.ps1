$ErrorActionPreference = "Stop"
$AppRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
. (Join-Path $PSScriptRoot "local_env.ps1")
$null = Initialize-LogisticsLocalEnvironment
Normalize-LogisticsProcessPath
$Python = Join-Path $AppRoot ".runtime\.venv\Scripts\pythonw.exe"
if ($env:LOGISTICS_PYTHON -and (Test-Path -LiteralPath $env:LOGISTICS_PYTHON -PathType Leaf)) {
    $candidatePythonw = Join-Path (Split-Path -Parent $env:LOGISTICS_PYTHON) "pythonw.exe"
    if (Test-Path -LiteralPath $candidatePythonw -PathType Leaf) { $Python = $candidatePythonw }
}
$Attendance = Join-Path $AppRoot "modules\attendance"

if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    Add-Type -AssemblyName PresentationFramework
    [System.Windows.MessageBox]::Show("최초 설치 / 복구를 먼저 실행하세요.", "출퇴근 자동화") | Out-Null
    exit 2
}

$env:PYTHONPATH = Join-Path $Attendance "src"
Start-Process -FilePath $Python -ArgumentList @("-m", "logistics_automation", "gui") -WorkingDirectory $Attendance
