$ErrorActionPreference = "Stop"
$AppRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$RuntimeRoot = Join-Path $AppRoot ".runtime"
$VenvRoot = Join-Path $RuntimeRoot ".venv"
$VenvPython = Join-Path $VenvRoot "Scripts\python.exe"
$Backend = Join-Path $AppRoot "backend"
$WaitressWheel = Join-Path $AppRoot "vendor\waitress-3.0.2-py3-none-any.whl"
. (Join-Path $AppRoot "scripts\local_env.ps1")

$Host.UI.RawUI.WindowTitle = "PMS 재고 운영 허브 - 최초 설치 / 복구"
Write-Host "PMS 재고 운영 허브 설치를 시작합니다." -ForegroundColor Cyan
Write-Host "앱 위치: $AppRoot"

function Test-Python312 {
    param([Parameter(Mandatory = $true)][string]$Executable)
    if (-not (Test-Path -LiteralPath $Executable -PathType Leaf)) { return $false }
    try {
        $version = & $Executable -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
        return $LASTEXITCODE -eq 0 -and "$version".Trim() -eq "3.12"
    }
    catch { return $false }
}

function Find-Python312 {
    if ($env:PMS_HUB_PYTHON -and (Test-Python312 $env:PMS_HUB_PYTHON)) {
        return [IO.Path]::GetFullPath($env:PMS_HUB_PYTHON)
    }
    try {
        $found = & py -3.12 -c "import sys; print(sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0 -and (Test-Python312 "$found".Trim())) { return "$found".Trim() }
    }
    catch { }
    foreach ($candidate in @(
        "$env:LocalAppData\Programs\Python\Python312\python.exe",
        "C:\Python312\python.exe"
    )) {
        if (Test-Python312 $candidate) { return $candidate }
    }
    return $null
}

function Invoke-Checked {
    param(
        [Parameter(Mandatory = $true)][string]$Executable,
        [Parameter(Mandatory = $true)][string[]]$Arguments,
        [Parameter(Mandatory = $true)][string]$FailureMessage
    )
    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$FailureMessage (종료 코드: $LASTEXITCODE)" }
}

New-Item -ItemType Directory -Path $RuntimeRoot -Force | Out-Null
if (-not (Test-Python312 $VenvPython)) {
    $basePython = Find-Python312
    if (-not $basePython) {
        Write-Host "Python 3.12가 필요합니다. 설치 후 다시 실행해 주세요." -ForegroundColor Yellow
        throw "사용 가능한 Python 3.12를 찾지 못했습니다."
    }
    Invoke-Checked $basePython @("-m", "venv", $VenvRoot) "가상환경 생성 실패"
}

Write-Host "백엔드 패키지 설치 중..." -ForegroundColor Cyan
if (Test-Path -LiteralPath $WaitressWheel -PathType Leaf) {
    Invoke-Checked $VenvPython @("-m", "pip", "install", "--disable-pip-version-check", $WaitressWheel) "Waitress 설치 실패"
}
Invoke-Checked $VenvPython @("-m", "pip", "install", "--disable-pip-version-check", "-e", $Backend) "백엔드 설치 실패"

Write-Host "로컬 데이터베이스 준비 중..." -ForegroundColor Cyan
$environment = Initialize-HubLocalEnvironment
Push-Location $Backend
try {
    Invoke-Checked $VenvPython @("manage.py", "migrate", "--noinput") "데이터베이스 준비 실패"
    Invoke-Checked $VenvPython @("manage.py", "check") "설정 검사 실패"
}
finally { Pop-Location }

@(
    "installed_at=$((Get-Date).ToString('s'))"
    "python=$VenvPython"
    "mode=single-pc-single-writer-sqlite"
    "data_root=$($environment.DataRoot)"
) | Set-Content -LiteralPath (Join-Path $RuntimeRoot "installed.txt") -Encoding UTF8

Write-Host ""
Write-Host "설치가 완료되었습니다." -ForegroundColor Green
Write-Host "처음 사용하는 경우 '관리자 계정 만들기'를 실행하세요."
Read-Host "Enter 키를 누르면 창이 닫힙니다"
