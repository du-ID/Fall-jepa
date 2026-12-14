param(
    [string]$Python = "python",
    [string]$ReleaseDir = "dist/1.5.0"
)

$ErrorActionPreference = "Stop"
$project = $PSScriptRoot
$workspace = Split-Path -Parent $project
$build = Join-Path $project ".build"
$dist = Join-Path $project $ReleaseDir

Push-Location -LiteralPath $workspace
try {
    $media = Join-Path $project "resources"
    $webEngineProcess = & $Python -c "from pathlib import Path; import PySide6; print(Path(PySide6.__file__).parent / 'QtWebEngineProcess.exe')"
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $webEngineProcess -PathType Leaf)) {
        throw "PySide6 QtWebEngineProcess.exe was not found in the selected Python environment."
    }
    & $Python -m PyInstaller --noconfirm --onefile --windowed --name "EquiGuard" `
        --paths $workspace --distpath $dist --workpath (Join-Path $build "pyinstaller-equiguard") `
        --specpath $build --add-data "$media;pc_manager/resources" --icon (Join-Path $media "equiguard.ico") `
        --hidden-import PySide6.QtWebEngineWidgets --hidden-import PySide6.QtWebChannel `
        --runtime-hook (Join-Path $project "pyinstaller_webengine.py") `
        --version-file (Join-Path $project "version-info.txt") `
        (Join-Path $project "launch.py")
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller exited with code $LASTEXITCODE."
    }
    Get-Item -LiteralPath (Join-Path $dist "EquiGuard.exe")
} finally {
    Pop-Location
}
