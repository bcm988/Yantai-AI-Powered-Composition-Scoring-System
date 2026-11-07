param([switch]$SkipInstall, [switch]$SkipBuild)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$pythonPath = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'

if (-not (Test-Path -LiteralPath $pythonPath)) {
    if ($SkipInstall) { throw 'Python environment is missing. Run without -SkipInstall first.' }
    python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Creating the Python environment failed.' }
}

if (-not $SkipInstall) {
    & $pythonPath -m pip install --disable-pip-version-check -r requirements.lock.txt
    if ($LASTEXITCODE -ne 0) { throw 'Installing Python dependencies failed.' }
    Push-Location frontend
    try {
        npm.cmd ci --no-audit --no-fund
        if ($LASTEXITCODE -ne 0) { throw 'Installing frontend dependencies failed.' }
    } finally { Pop-Location }
}

if (-not $SkipBuild) {
    Push-Location frontend
    try {
        npm.cmd run build
        if ($LASTEXITCODE -ne 0) { throw 'Building the frontend failed.' }
    } finally { Pop-Location }
}

if (-not (Test-Path -LiteralPath 'frontend\dist\index.html')) { throw 'The frontend is not built. Run without -SkipBuild.' }
Write-Host 'Yantai is starting. Open http://127.0.0.1:8000 (unless APP_HOST/APP_PORT was configured).'
Write-Host 'Press Ctrl+C to stop the server.'
& $pythonPath run.py
