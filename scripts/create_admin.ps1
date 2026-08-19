$ErrorActionPreference = "Stop"
$AppRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Python = Join-Path $AppRoot ".runtime\.venv\Scripts\python.exe"
if ($env:PMS_HUB_PYTHON -and (Test-Path -LiteralPath $env:PMS_HUB_PYTHON -PathType Leaf)) {
    $Python = [IO.Path]::GetFullPath($env:PMS_HUB_PYTHON)
}
$Backend = Join-Path $AppRoot "backend"
. (Join-Path $AppRoot "scripts\local_env.ps1")
Initialize-HubLocalEnvironment | Out-Null

$Host.UI.RawUI.WindowTitle = "PMS 재고 운영 허브 - 관리자 계정 만들기"
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    Write-Host "최초 설치 / 복구를 먼저 실행하세요." -ForegroundColor Yellow
    Read-Host "Enter 키를 누르면 창이 닫힙니다"
    exit 2
}

Push-Location $Backend
try {
    & $Python manage.py migrate --noinput
    if ($LASTEXITCODE -ne 0) { throw "데이터베이스 준비 실패" }
    Write-Host ""
    Write-Host "관리자 아이디, 이메일(선택), 비밀번호를 입력하세요." -ForegroundColor Cyan
    & $Python manage.py createsuperuser
}
finally { Pop-Location }
Write-Host ""
Read-Host "완료되었습니다. Enter 키를 누르면 창이 닫힙니다"
