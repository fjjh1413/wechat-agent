$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$VenvPython = Join-Path $RepoRoot ".venv\Scripts\python.exe"
$Python = if (Test-Path $VenvPython) { $VenvPython } else { "python" }

Push-Location $RepoRoot
try {
    & $Python -m ruff check .
    & $Python -m mypy src
    & $Python -m pytest
    & $Python -m compileall src
    $env:PYTHONUTF8 = "1"
    $env:PYTHONIOENCODING = "utf-8"
    & $Python -m pip_audit --skip-editable --progress-spinner off

    Push-Location frontend
    try {
        npm ci
        npm run lint
        npm run test
        npm run build
    }
    finally {
        Pop-Location
    }
}
finally {
    Pop-Location
}
