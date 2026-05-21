param(
    [string]$PythonExe = "python",
    [string]$InnoSetupCompiler = "iscc"
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $repoRoot

function Resolve-RuntimeDataDir {
    if ($env:TABLE_STATS_DATA_DIR) {
        return [System.IO.Path]::GetFullPath($env:TABLE_STATS_DATA_DIR)
    }
    if ($env:LOCALAPPDATA) {
        return (Join-Path $env:LOCALAPPDATA "TableStatsTool\data")
    }
    return (Join-Path $repoRoot "data")
}

function Copy-SeedFileIfExists {
    param(
        [string]$SourcePath,
        [string]$DestinationPath
    )

    if (-not (Test-Path $SourcePath)) {
        return $false
    }

    $destinationDir = Split-Path -Parent $DestinationPath
    if ($destinationDir) {
        New-Item -ItemType Directory -Force -Path $destinationDir | Out-Null
    }

    Copy-Item -Force $SourcePath $DestinationPath
    return $true
}

function Stage-SeedData {
    param(
        [string]$SourceDir,
        [string]$StagingDir
    )

    Remove-Item -Recurse -Force $StagingDir -ErrorAction SilentlyContinue
    New-Item -ItemType Directory -Force -Path $StagingDir | Out-Null

    $seededItems = @()

    $templatesSource = Join-Path $SourceDir "templates"
    $templatesDestination = Join-Path $StagingDir "templates"
    if (Test-Path $templatesSource) {
        Copy-Item -Recurse -Force $templatesSource $templatesDestination
        $seededItems += "templates"
    }

    $extractTemplatesSource = Join-Path $SourceDir "extract_templates"
    $extractTemplatesDestination = Join-Path $StagingDir "extract_templates"
    if (Test-Path $extractTemplatesSource) {
        Copy-Item -Recurse -Force $extractTemplatesSource $extractTemplatesDestination
        $seededItems += "extract_templates"
    }

    foreach ($filename in @("spec_memory.json", "spec_rule_pack.json", "extract_template_settings.json")) {
        $sourcePath = Join-Path $SourceDir $filename
        $destinationPath = Join-Path $StagingDir $filename
        if (Copy-SeedFileIfExists -SourcePath $sourcePath -DestinationPath $destinationPath) {
            $seededItems += $filename
        }
    }

    $manifest = @{
        source_data_dir = $SourceDir
        seeded_items = $seededItems
        built_at = (Get-Date).ToString("s")
    }
    $manifestPath = Join-Path $StagingDir ".seed-manifest.json"
    $manifest | ConvertTo-Json | Set-Content -Path $manifestPath -Encoding UTF8

    if ($seededItems.Count -eq 0) {
        Write-Warning "No rule seed data was found in $SourceDir. Installer will be built without preloaded rules."
    } else {
        Write-Host ("Staged seed data: " + ($seededItems -join ", "))
    }
}

Write-Host "Cleaning previous build artifacts..."
Remove-Item -Recurse -Force "$repoRoot\\build" -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force "$repoRoot\\dist" -ErrorAction SilentlyContinue

$runtimeDataDir = Resolve-RuntimeDataDir
$seedDataDir = Join-Path $repoRoot "windows\seed_data"
Write-Host "Staging seed data from $runtimeDataDir ..."
Stage-SeedData -SourceDir $runtimeDataDir -StagingDir $seedDataDir

Write-Host "Building Windows app bundle with PyInstaller..."
& $PythonExe -m PyInstaller "$repoRoot\\windows\\table_stats_tool.spec" --noconfirm --clean

Write-Host "Building installer with Inno Setup..."
& $InnoSetupCompiler "$repoRoot\\windows\\installer.iss"

Write-Host "Installer build completed."
