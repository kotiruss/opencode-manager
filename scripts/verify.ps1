[CmdletBinding()]
param()

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'

if (-not (Test-Path -LiteralPath $python)) {
    Write-Host "[FAIL] .venv not found: $python" -ForegroundColor Red
    Write-Host "Run setup_venv.bat first." -ForegroundColor Yellow
    exit 1
}

Push-Location $root
try {
    Write-Host "== pytest ==" -ForegroundColor Cyan
    & $python -m pytest -q
    $pytestCode = $LASTEXITCODE

    Write-Host "== ruff ==" -ForegroundColor Cyan
    & $python -m ruff check .
    $ruffCode = $LASTEXITCODE
}
finally {
    Pop-Location
}

if ($pytestCode -ne 0 -or $ruffCode -ne 0) {
    Write-Host "[FAIL] pytest=$pytestCode ruff=$ruffCode" -ForegroundColor Red
    exit 1
}

Write-Host "[OK] pytest and ruff passed." -ForegroundColor Green
exit 0
