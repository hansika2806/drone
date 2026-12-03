$ErrorActionPreference = "Stop"

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$databasePath = Join-Path $repoRoot "tmp\precomputed_demo\drone_security_demo.sqlite3"
$auditPath = Join-Path $repoRoot "tmp\precomputed_demo\drone_security_demo.jsonl"
$pythonPath = Join-Path $repoRoot ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $databasePath -PathType Leaf)) {
    throw "Prepared demo database is missing: $databasePath"
}
if (-not (Test-Path -LiteralPath $auditPath -PathType Leaf)) {
    throw "Prepared demo audit journal is missing: $auditPath"
}
if (-not (Test-Path -LiteralPath $pythonPath -PathType Leaf)) {
    throw "Project virtual environment not found. Create it and install requirements first."
}

$previousDatabasePath = $env:DRONE_SECURITY_DB_PATH
$previousAuditPath = $env:DRONE_SECURITY_AUDIT_PATH
$env:DRONE_SECURITY_DB_PATH = $databasePath
$env:DRONE_SECURITY_AUDIT_PATH = $auditPath

Push-Location $repoRoot
try {
    Write-Host "Using isolated precomputed demo database: $databasePath"
    Write-Host "Open http://127.0.0.1:8001 after startup. Press Ctrl+C to stop."
    & $pythonPath -m uvicorn drone_security.api:app --app-dir src --host 127.0.0.1 --port 8001
}
finally {
    Pop-Location
    if ($null -eq $previousDatabasePath) {
        Remove-Item Env:DRONE_SECURITY_DB_PATH -ErrorAction SilentlyContinue
    }
    else {
        $env:DRONE_SECURITY_DB_PATH = $previousDatabasePath
    }
    if ($null -eq $previousAuditPath) {
        Remove-Item Env:DRONE_SECURITY_AUDIT_PATH -ErrorAction SilentlyContinue
    }
    else {
        $env:DRONE_SECURITY_AUDIT_PATH = $previousAuditPath
    }
}
