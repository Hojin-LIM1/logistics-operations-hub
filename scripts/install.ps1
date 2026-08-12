$ErrorActionPreference = "Stop"
$AppRoot = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$RuntimeRoot = Join-Path $AppRoot ".runtime"
$VenvRoot = Join-Path $RuntimeRoot ".venv"
$VenvPython = Join-Path $VenvRoot "Scripts\python.exe"
$Attendance = Join-Path $AppRoot "modules\attendance"
$Returns = Join-Path $AppRoot "modules\returns"
$WaitressWheel = Join-Path $AppRoot "vendor\waitress-3.0.2-py3-none-any.whl"
. (Join-Path $AppRoot "scripts\local_env.ps1")

$Host.UI.RawUI.WindowTitle = "물류 통합 앱 - 최초 설치 / 복구"
Write-Host "물류 사무업무 통합 앱 설치를 시작합니다." -ForegroundColor Cyan
Write-Host "앱 위치: $AppRoot"

function Test-PythonExecutable {
    param([Parameter(Mandatory = $true)][string]$Executable)
    if (-not (Test-Path -LiteralPath $Executable -PathType Leaf)) { return $false }
    try {
        $version = & $Executable -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>$null
        if ($LASTEXITCODE -ne 0) { return $false }
        $parts = "$version".Trim().Split('.')
        return [int]$parts[0] -eq 3 -and [int]$parts[1] -eq 12
    }
    catch { return $false }
}

function Find-Python {
    if ($env:LOGISTICS_PYTHON -and (Test-PythonExecutable $env:LOGISTICS_PYTHON)) {
        return $env:LOGISTICS_PYTHON
    }

    $candidates = New-Object System.Collections.Generic.List[string]
    foreach ($version in @("3.12")) {
        try {
            $found = & py "-$version" -c "import sys; print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $found) { $candidates.Add("$found".Trim()) }
        }
        catch { }
    }

    $candidates.Add("$env:LocalAppData\Programs\Python\Python312\python.exe")
    $candidates.Add("C:\Python312\python.exe")

    try {
        $command = Get-Command python.exe -ErrorAction SilentlyContinue
        if ($command -and $command.Source) { $candidates.Add($command.Source) }
    }
    catch { }

    foreach ($candidate in $candidates) {
        if (Test-PythonExecutable $candidate) { return $candidate }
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

if (-not (Test-PythonExecutable $VenvPython)) {
    $BasePython = Find-Python
    if (-not $BasePython) {
        Write-Host ""
        Write-Host "Python 3.12가 필요합니다." -ForegroundColor Yellow
        Write-Host "공식 Python 설치 시 'Add python.exe to PATH'를 선택한 뒤 이 설치를 다시 실행하세요."
        Start-Process "https://www.python.org/downloads/release/python-31210/"
        throw "사용 가능한 Python 3.12를 찾지 못했습니다."
    }
    Write-Host "공용 가상환경 생성: $BasePython"
    Invoke-Checked $BasePython @("-m", "venv", $VenvRoot) "가상환경 생성 실패"
}

Write-Host "Python 패키지 설치 중..." -ForegroundColor Cyan
Invoke-Checked $VenvPython @("-m", "pip", "install", "--disable-pip-version-check", "--upgrade", "pip") "pip 준비 실패"
Invoke-Checked $VenvPython @("-m", "pip", "install", "--disable-pip-version-check", "-e", "${Attendance}[ocr]") "출퇴근 모듈 설치 실패"
if (Test-Path -LiteralPath $WaitressWheel -PathType Leaf) {
    Invoke-Checked $VenvPython @("-m", "pip", "install", "--disable-pip-version-check", $WaitressWheel) "Waitress 설치 실패"
}
Invoke-Checked $VenvPython @("-m", "pip", "install", "--disable-pip-version-check", "-e", $Returns) "반품 모듈 설치 실패"

Write-Host "반품 로컬 데이터베이스 준비 중..." -ForegroundColor Cyan
$LocalEnvironment = Initialize-LogisticsLocalEnvironment
Push-Location $Returns
try {
    Invoke-Checked $VenvPython @("manage.py", "migrate", "--noinput") "반품 데이터베이스 준비 실패"
    Invoke-Checked $VenvPython @("manage.py", "check") "반품 설정 검사 실패"
}
finally { Pop-Location }

$marker = Join-Path $RuntimeRoot "installed.txt"
@(
    "installed_at=$((Get-Date).ToString('s'))"
    "python=$VenvPython"
    "mode=single-pc-sqlite"
    "data_root=$($LocalEnvironment.DataRoot)"
) | Set-Content -LiteralPath $marker -Encoding UTF8

Write-Host ""
Write-Host "설치가 완료되었습니다." -ForegroundColor Green
Write-Host "반품 프로세스를 처음 사용한다면 통합 앱에서 '관리자 설정'을 실행하세요."
Read-Host "Enter 키를 누르면 창이 닫힙니다"
