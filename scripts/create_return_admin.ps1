$ErrorActionPreference = "Stop"
$AppRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Python = Join-Path $AppRoot ".runtime\.venv\Scripts\python.exe"
if ($env:LOGISTICS_PYTHON -and (Test-Path -LiteralPath $env:LOGISTICS_PYTHON -PathType Leaf)) {
    $Python = [IO.Path]::GetFullPath($env:LOGISTICS_PYTHON)
}
$Returns = Join-Path $AppRoot "modules\returns"
. (Join-Path $AppRoot "scripts\local_env.ps1")
$LocalEnvironment = Initialize-LogisticsLocalEnvironment

$Host.UI.RawUI.WindowTitle = "반품 프로세스 - 관리자 설정"
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    Write-Host "최초 설치 / 복구를 먼저 실행하세요." -ForegroundColor Yellow
    Read-Host "Enter 키를 누르면 창이 닫힙니다"
    exit 2
}

Push-Location $Returns
try {
    & $Python manage.py migrate --noinput
    if ($LASTEXITCODE -ne 0) { throw "데이터베이스 준비 실패" }
    Write-Host ""
    Write-Host "반품 관리자 계정을 생성합니다." -ForegroundColor Cyan
    & $Python manage.py createsuperuser
}
finally { Pop-Location }

Write-Host ""
Read-Host "완료되었습니다. Enter 키를 누르면 창이 닫힙니다"
