param([switch]$SkipInstall, [switch]$SkipFrontend, [string]$IsccPath)

$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
if (-not $IsccPath) {
    $compiler = Get-Command ISCC.exe -ErrorAction SilentlyContinue
    if ($compiler) {
        $IsccPath = $compiler.Source
    } else {
        $IsccPath = @(
            (Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe'),
            (Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe')
        ) | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
    }
}
if (-not $IsccPath -or -not (Test-Path -LiteralPath $IsccPath -PathType Leaf)) {
    throw 'Install Inno Setup 6.7.3 (winget install -e --id JRSoftware.InnoSetup --version 6.7.3) or pass -IsccPath.'
}
$releaseVersion = (Get-Content -Raw -LiteralPath 'frontend\package.json' | ConvertFrom-Json).version
if ($releaseVersion -notmatch '^\d+\.\d+\.\d+$') { throw 'Expected a three-part release version.' }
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
& $pythonPath -m PyInstaller --noconfirm --clean --onedir --windowed --name Yantai --icon $iconSource --distpath .build\desktop-release --workpath .build\pyinstaller-release --specpath .build --add-data $assetSource --collect-all webview --collect-all pythonnet --collect-all clr_loader --collect-data certifi --hidden-import uvicorn.logging --hidden-import uvicorn.protocols.http.h11_impl --hidden-import uvicorn.lifespan.on --exclude-module pytest --exclude-module tkinter desktop.py
if ($LASTEXITCODE -ne 0) { throw 'Building the desktop executable failed.' }
Copy-Item -LiteralPath assets\Yantai.exe.config -Destination .build\desktop-release\Yantai\Yantai.exe.config -Force
New-Item -ItemType Directory -Force -Path release | Out-Null
& $pythonPath tools\package_desktop.py
if ($LASTEXITCODE -ne 0) { throw 'Creating the portable ZIP failed.' }
& $IsccPath "/DAppVersion=$releaseVersion" 'packaging\yantai.iss'
if ($LASTEXITCODE -ne 0) { throw 'Creating the installer failed.' }
Write-Host "Installer: release\Yantai-$releaseVersion-Windows-x64-Setup.exe"
