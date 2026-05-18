param(
    [string]$PythonExe = "python",
    [string]$InnoSetupCompiler = "iscc"
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $repoRoot

Write-Host "Cleaning previous build artifacts..."
Remove-Item -Recurse -Force "$repoRoot\\build" -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force "$repoRoot\\dist" -ErrorAction SilentlyContinue

Write-Host "Building Windows app bundle with PyInstaller..."
& $PythonExe -m PyInstaller "$repoRoot\\windows\\table_stats_tool.spec" --noconfirm --clean

Write-Host "Building installer with Inno Setup..."
& $InnoSetupCompiler "$repoRoot\\windows\\installer.iss"

Write-Host "Installer build completed."
