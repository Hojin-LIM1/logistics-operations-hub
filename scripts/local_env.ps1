$ErrorActionPreference = "Stop"

function Normalize-HubProcessPath {
    $pathValue = $env:Path
    if (-not [string]::IsNullOrWhiteSpace($pathValue)) {
        [Environment]::SetEnvironmentVariable("PATH", $null, "Process")
        [Environment]::SetEnvironmentVariable("Path", $pathValue, "Process")
    }
}

function Initialize-HubLocalEnvironment {
    $dataRoot = $env:PMS_HUB_DATA_DIR
    if ([string]::IsNullOrWhiteSpace($dataRoot)) {
        $localRoot = [Environment]::GetFolderPath([Environment+SpecialFolder]::LocalApplicationData)
        if ([string]::IsNullOrWhiteSpace($localRoot)) {
            throw "Windows 로컬 앱 데이터 폴더를 찾을 수 없습니다."
        }
        $dataRoot = Join-Path $localRoot "PMSInventoryOperationsHub"
    }
    else {
        $dataRoot = [IO.Path]::GetFullPath($dataRoot)
    }

    $logsRoot = Join-Path $dataRoot "logs"
    $historyRoot = Join-Path $dataRoot "history"
    $secretFile = Join-Path $dataRoot "local.secret"
    New-Item -ItemType Directory -Path $dataRoot, $logsRoot, $historyRoot -Force | Out-Null

    if (-not (Test-Path -LiteralPath $secretFile -PathType Leaf)) {
        $bytes = New-Object byte[] 48
        $generator = [System.Security.Cryptography.RandomNumberGenerator]::Create()
        try { $generator.GetBytes($bytes) }
        finally { $generator.Dispose() }
        [IO.File]::WriteAllText(
            $secretFile,
            [Convert]::ToBase64String($bytes),
            (New-Object Text.UTF8Encoding($false))
        )
    }

    $env:DJANGO_SETTINGS_MODULE = "config.settings_local"
    $env:DJANGO_SECRET_KEY = (Get-Content -LiteralPath $secretFile -Raw -Encoding UTF8).Trim()
    $env:DJANGO_DEBUG = "false"
    $env:DJANGO_ALLOWED_HOSTS = "localhost,127.0.0.1"
    $env:DB_ENGINE = "sqlite"
    $env:LOGISTICS_DATA_DIR = $dataRoot
    $env:LOGISTICS_HISTORY_DIR = $historyRoot

    return [PSCustomObject]@{
        DataRoot = $dataRoot
        LogsRoot = $logsRoot
        HistoryRoot = $historyRoot
        SecretFile = $secretFile
        Database = (Join-Path $dataRoot "operations.sqlite3")
    }
}
