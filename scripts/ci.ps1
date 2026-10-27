<#
LedgerIQ local CI: the same checks as .github/workflows/ci.yml.
Nothing here touches backend/data: backend tests use a temporary data directory (tests/conftest.py),
the production build is written to %TEMP%, and the end-to-end tests start their own isolated backend.

Usage (from the project root, PowerShell):
  $env:LEDGERIQ_PYTHON = "C:\path\to\venv\Scripts\python.exe"   # venv with backend/requirements-dev.txt
  .\scripts\ci.ps1              # everything
  .\scripts\ci.ps1 -SkipE2E     # without the browser tests
#>
param([switch]$SkipE2E)
# Not "Stop": Windows PowerShell 5.1 turns any stderr line of a native tool (uvicorn and npm log
# there) into a terminating error. Each step is judged by its exit code instead.
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
$python = if ($env:LEDGERIQ_PYTHON) { $env:LEDGERIQ_PYTHON } else { "python" }
$results = [ordered]@{}

function Step([string]$name, [scriptblock]$body) {
  Write-Host "`n=== $name ===" -ForegroundColor Cyan
  $started = Get-Date
  & $body
  $ok = $LASTEXITCODE -eq 0
  $results[$name] = "{0} ({1:n0} s)" -f ($(if ($ok) { "PASS" } else { "FAIL" })), ((Get-Date) - $started).TotalSeconds
  if (-not $ok) { Summary; exit 1 }
}

function Summary {
  Write-Host "`n=== Summary ===" -ForegroundColor Cyan
  $results.GetEnumerator() | ForEach-Object { Write-Host ("{0,-28} {1}" -f $_.Key, $_.Value) }
}

Push-Location $root
try {
  Step "Python version" { & $python --version }
  Step "Backend dependency check" { & $python -m pip check }
  Push-Location backend
  try { Step "Backend tests (pytest)" { & $python -m pytest -q -p no:cacheprovider } } finally { Pop-Location }
  Step "Frontend type check" { npm run check }
  Step "Frontend unit tests" { npm test }
  $out = Join-Path $env:TEMP "ledgeriq-ci-build"
  Step "Frontend production build" { npx vite build --outDir $out --emptyOutDir }
  if (-not $SkipE2E) {
    $env:LEDGERIQ_PYTHON = $python
    Step "End-to-end tests" { npx playwright test }
  }
  Summary
} finally { Pop-Location }
