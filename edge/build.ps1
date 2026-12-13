param(
    [string]$Python = "python",
    [string[]]$DependencyPath = @(),
    [switch]$Console
)

$ErrorActionPreference = "Stop"
$project = $PSScriptRoot
$workspace = Split-Path -Parent $project
$algorithm = Join-Path $workspace "Fall-JEPA-designed for ICT-v1.0-powered by V4.1"
$build = Join-Path $project ".build"
$dist = Join-Path $project "dist"
$dependencies = @($DependencyPath | ForEach-Object { (Resolve-Path -LiteralPath $_).Path })
$bootstrap = "import sys,runpy; n=int(sys.argv[1]); sys.path[:0]=sys.argv[2:2+n]; del sys.argv[1:2+n]; runpy.run_module('PyInstaller',run_name='__main__')"
$name = if ($Console) { "Fall-JEPA-Edge-Debug" } else { "Fall-JEPA-Edge" }
$displayMode = if ($Console) { "--console" } else { "--windowed" }
if ($Console) { $dist = $build }

Push-Location -LiteralPath $workspace
try {
    $args = @(
        "--noconfirm", "--onedir", $displayMode, "--name", $name,
        "--paths", $workspace, "--paths", $algorithm,
        "--distpath", $dist, "--workpath", (Join-Path $build "pyinstaller"), "--specpath", $build,
        "--add-data", "$algorithm/models;edge/models",
        "--add-data", "$project/config.example.json;edge",
        "--add-data", "$workspace/common/contracts/json-schema;common/contracts/json-schema",
        "--add-data", "$workspace/common/contracts/enums;common/contracts/enums",
        "--add-data", "$workspace/common/contracts/asyncapi;common/contracts/asyncapi",
        "--collect-binaries", "onnxruntime",
        "--add-data", "$algorithm/weights/person_ssdlite320.pth;weights",
        "--copy-metadata", "torch", "--copy-metadata", "torchvision",
        "--exclude-module", "scipy",
        "--exclude-module", "pandas", "--exclude-module", "matplotlib", "--exclude-module", "IPython",
        "--exclude-module", "pytest",
        "--exclude-module", "onnxruntime.transformers", "--exclude-module", "pkg_resources",
        (Join-Path $project "launch.py")
    )
    foreach ($dependency in $dependencies) {
        $args = @("--paths", $dependency) + $args
    }
    & $Python -c $bootstrap $dependencies.Count @dependencies @args
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller exited with code $LASTEXITCODE."
    }
    $bundle = Join-Path $dist $name
    Copy-Item -LiteralPath (Join-Path $project "config.example.json") -Destination $bundle
    Copy-Item -LiteralPath (Join-Path $project "README.md") -Destination $bundle
    Copy-Item -LiteralPath (Join-Path $project "design.md") -Destination $bundle
    Copy-Item -LiteralPath (Join-Path $project "checklist-audit.md") -Destination $bundle
    Get-Item -LiteralPath (Join-Path $bundle "$name.exe")
} finally {
    Pop-Location
}
