# MultiPlatformPublisher v3 — Windows 10/11 Native Installer
# Strictly native Windows (NO WSL2, NO Docker).
$ErrorActionPreference = "Stop"

$ProjectRoot = (Resolve-Path "$PSScriptRoot\..\..").Path
Set-Location $ProjectRoot

Write-Host "==> Checking Python 3.11+ ..." -ForegroundColor Cyan
$py = Get-Command python -ErrorAction SilentlyContinue
if (-not $py) {
    throw "Python not found in PATH. Install Python 3.11+ (64-bit) from python.org."
}

$ver = & python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
$parts = $ver.Split(".")
if ([int]$parts[0] -lt 3 -or ([int]$parts[0] -eq 3 -and [int]$parts[1] -lt 11)) {
    throw "Python 3.11+ is required (found $ver)."
}

if (-not (Test-Path ".venv")) {
    Write-Host "==> Creating virtual environment (.venv) ..." -ForegroundColor Cyan
    & python -m venv .venv
}

$VenvPy = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
Write-Host "==> Installing dependencies ..." -ForegroundColor Cyan
& $VenvPy -m pip install --upgrade pip
& $VenvPy -m pip install -e ".[full]"

Write-Host "==> Initializing MultiPlatformPublisher (DPAPI Master Key + WAL DB) ..." -ForegroundColor Cyan
& $VenvPy -m mpp init
& $VenvPy -m mpp doctor

Write-Host "`nInstallation complete! Run scripts\windows\start_dashboard.bat or start_publisher.bat." -ForegroundColor Green
