param([switch]$SkipInstall, [switch]$SkipFrontend)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$pythonPath = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonPath)) {
    python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Creating the Python environment failed.' }
}
if (-not $SkipInstall) {
    & $pythonPath -m pip install --disable-pip-version-check -r requirements-desktop.txt
    if ($LASTEXITCODE -ne 0) { throw 'Installing desktop dependencies failed.' }
}
if (-not $SkipFrontend) {
    Push-Location frontend
    try {
        if (-not $SkipInstall) {
            npm.cmd ci --no-audit --no-fund
            if ($LASTEXITCODE -ne 0) { throw 'Installing frontend dependencies failed.' }
        }
        npm.cmd run build
        if ($LASTEXITCODE -ne 0) { throw 'Building the frontend failed.' }
    } finally { Pop-Location }
}
if (-not (Test-Path -LiteralPath 'frontend\dist\index.html')) { throw 'Build the frontend first.' }
& $pythonPath tools\build_icon.py
if ($LASTEXITCODE -ne 0) { throw 'Creating the icon failed.' }
$assetSource = (Join-Path $PSScriptRoot 'frontend\dist') + ';frontend\dist'
$iconSource = Join-Path $PSScriptRoot 'assets\yantai.ico'
& $pythonPath -m PyInstaller --noconfirm --clean --onedir --windowed --name Yantai --icon $iconSource --distpath .build\desktop --workpath .build\pyinstaller --specpath .build --add-data $assetSource --collect-all webview --collect-all pythonnet --collect-all clr_loader --collect-data certifi --hidden-import uvicorn.logging --hidden-import uvicorn.protocols.http.h11_impl --hidden-import uvicorn.lifespan.on --exclude-module pytest --exclude-module tkinter desktop.py
if ($LASTEXITCODE -ne 0) { throw 'Building the desktop executable failed.' }
Copy-Item -LiteralPath assets\Yantai.exe.config -Destination .build\desktop\Yantai\Yantai.exe.config -Force
Copy-Item -LiteralPath .build\desktop\Yantai\Yantai.exe -Destination .\Yantai.exe -Force
Copy-Item -LiteralPath assets\Yantai.exe.config -Destination .\Yantai.exe.config -Force
Copy-Item -LiteralPath .build\desktop\Yantai\_internal -Destination . -Recurse -Force
New-Item -ItemType Directory -Force -Path release | Out-Null
& $pythonPath tools\package_desktop.py
if ($LASTEXITCODE -ne 0) { throw 'Creating the portable ZIP failed.' }
Write-Host 'Desktop executable: Yantai.exe'
Write-Host 'Portable package: release\Yantai-V1.0-Windows-x64.zip'
