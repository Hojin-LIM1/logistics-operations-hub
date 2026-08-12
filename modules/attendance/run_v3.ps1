$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $Python)) {
    throw "Python v3가 설치되지 않았습니다. install_v3.ps1을 먼저 실행해 주세요."
}

$env:PYTHONPATH = Join-Path $ProjectRoot "src"
& $Python -m logistics_automation gui
