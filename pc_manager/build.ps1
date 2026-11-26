param(
    [string]$Python = "python",
    [string]$ReleaseDir = "dist/1.3.0"
)

$ErrorActionPreference = "Stop"
$project = $PSScriptRoot
$workspace = Split-Path -Parent $project
$build = Join-Path $project ".build"
$dist = Join-Path $project $ReleaseDir

Push-Location -LiteralPath $workspace
try {
    $media = Join-Path $project "resources"
    & $Python -m PyInstaller --noconfirm --onefile --windowed --name "Fall-JEPA-Manager" `
        --paths $workspace --distpath $dist --workpath (Join-Path $build "pyinstaller") `
        --specpath $build --add-data "$media;pc_manager/resources" --icon (Join-Path $media "manager.ico") `
        (Join-Path $project "launch.py")
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller exited with code $LASTEXITCODE."
    }
    Get-Item -LiteralPath (Join-Path $dist "Fall-JEPA-Manager.exe")
} finally {
    Pop-Location
}
