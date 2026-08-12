$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $ProjectRoot

function Invoke-CheckedNative {
    param(
        [Parameter(Mandatory = $true)][string]$Executable,
        [Parameter(Mandatory = $true)][string[]]$Arguments,
        [Parameter(Mandatory = $true)][string]$FailureMessage
    )

    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$FailureMessage (종료 코드: $LASTEXITCODE)"
    }
}

if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
    throw "Python 3.11 이상을 먼저 설치해 주세요."
}

$PythonSpec = $null
foreach ($Candidate in @("-3.12", "-3.11")) {
    & py $Candidate -c "import sys; print(sys.version.split()[0])" *> $null
    if ($LASTEXITCODE -eq 0) {
        $PythonSpec = $Candidate
        break
    }
}
if (-not $PythonSpec) {
    throw "Python 3.11 또는 3.12를 찾지 못했습니다."
}

if (-not (Test-Path -LiteralPath ".venv\Scripts\python.exe")) {
    Invoke-CheckedNative "py" @($PythonSpec, "-m", "venv", ".venv") "가상환경 생성 실패"
}

$VenvPython = ".venv\Scripts\python.exe"
Invoke-CheckedNative $VenvPython @("-m", "pip", "install", "--upgrade", "pip") "pip 업그레이드 실패"
Invoke-CheckedNative $VenvPython @("-m", "pip", "install", "-e", ".[ocr,build]") "Python v3 설치 실패"

Write-Host ""
$Tesseract = Get-Command tesseract -ErrorAction SilentlyContinue
if (-not $Tesseract) {
    Write-Warning "엑셀 자동화 설치는 완료됐지만 Tesseract가 없어 로컬 OCR은 사용할 수 없습니다."
}
else {
    $Languages = & $Tesseract.Source --list-langs 2>$null
    if ($LASTEXITCODE -ne 0 -or $Languages -notcontains "kor") {
        Write-Warning "Tesseract 한국어(kor) 데이터가 없어 한글 OCR 정확도를 보장할 수 없습니다."
    }
    else {
        Write-Host "Tesseract 한국어 OCR 확인 완료."
    }
}
Write-Host "Python v3 설치 완료. run_v3.ps1을 실행해 주세요."
