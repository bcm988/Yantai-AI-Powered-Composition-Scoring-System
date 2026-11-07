param(
    [string]$Target = '',
    [string]$Name = '砚台 · AI 作文评阅',
    [string]$Destination = '',
    [switch]$StartMenu
)

$ErrorActionPreference = 'Stop'
if (-not $Target) { $Target = Join-Path (Split-Path -Parent $PSScriptRoot) 'Yantai.exe' }
if (-not (Test-Path -LiteralPath $Target)) { throw "找不到目标程序：$Target（请先构建桌面版）" }
$targetPath = (Resolve-Path -LiteralPath $Target).Path
$workFolder = Split-Path -Parent $targetPath

# 快捷方式的图标来自目标 EXE 内嵌的图标资源。显式写 IconLocation，
# 可以避免系统退回白纸图标，也让任务栏、开始菜单与 EXE 的砚台图标一致。
$shell = New-Object -ComObject WScript.Shell

function New-Shortcut([string]$linkPath) {
    $shortcut = $shell.CreateShortcut($linkPath)
    $shortcut.TargetPath = $targetPath
    $shortcut.WorkingDirectory = $workFolder
    $shortcut.IconLocation = "$targetPath,0"
    $shortcut.Description = '砚台 AI 作文评阅系统'
    $shortcut.WindowStyle = 1
    $shortcut.Save()
    Write-Host "已创建：$linkPath"
}

$folders = @()
if ($Destination) { $folders += $Destination } else { $folders += [Environment]::GetFolderPath('Desktop') }
if ($StartMenu) { $folders += [Environment]::GetFolderPath('Programs') }

foreach ($folder in $folders) {
    if (-not (Test-Path -LiteralPath $folder)) { New-Item -ItemType Directory -Force -Path $folder | Out-Null }
    New-Shortcut (Join-Path $folder "$Name.lnk")
}
Write-Host '若图标仍显示旧样式，请运行 ie4uinit.exe -show 刷新图标缓存。'
