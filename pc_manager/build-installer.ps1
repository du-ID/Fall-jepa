param(
    [string]$CompilerPath,
    [string]$ReleaseDir = 'dist/1.3.0'
)

$ErrorActionPreference = 'Stop'

if (-not $CompilerPath) {
    $localCompiler = Join-Path $PSScriptRoot '.build/installer-tools/compiler/ISCC.exe'
    $installedCompiler6 = Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6/ISCC.exe'
    $installedCompiler7 = Join-Path $env:ProgramFiles 'Inno Setup 7/ISCC.exe'
    foreach ($candidate in @($localCompiler, $installedCompiler7, $installedCompiler6)) {
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {
            $CompilerPath = $candidate
            break
        }
    }
    if (-not $CompilerPath) {
        $CompilerPath = (Get-Command ISCC.exe -ErrorAction SilentlyContinue).Source
    }
}

if (-not $CompilerPath -or -not (Test-Path -LiteralPath $CompilerPath -PathType Leaf)) {
    throw 'Inno Setup compiler was not found. Specify -CompilerPath with the path to ISCC.exe.'
}
$distribution = Join-Path $PSScriptRoot $ReleaseDir
if (-not (Test-Path -LiteralPath (Join-Path $distribution 'Fall-JEPA-Manager.exe') -PathType Leaf)) {
    throw "Build the standalone executable under $distribution before compiling the installer."
}

$compilerDir = Split-Path -Parent (Resolve-Path -LiteralPath $CompilerPath).Path
$options = @("/DReleaseDir=$((Resolve-Path -LiteralPath $distribution).Path)")
if (Test-Path -LiteralPath (Join-Path $compilerDir 'Languages/ChineseSimplified.isl') -PathType Leaf) {
    $options += '/DHasChineseMessages'
}

& $CompilerPath @options (Join-Path $PSScriptRoot 'installer.iss')
if ($LASTEXITCODE -ne 0) {
    throw "Installer compilation failed with exit code $LASTEXITCODE."
}
