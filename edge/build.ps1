param(
    [string]$Python = "python",
    [string[]]$DependencyPath = @(),
    [string]$OutputDirectory,
    [switch]$Console
)

$ErrorActionPreference = "Stop"
$project = $PSScriptRoot
$workspace = Split-Path -Parent $project
$algorithm = Join-Path $workspace "Fall-JEPA-designed for ICT-v1.0-powered by V4.1"
$build = Join-Path $project ".build"
$dist = Join-Path $project "dist"
$dependencies = @($DependencyPath | ForEach-Object { (Resolve-Path -LiteralPath $_).Path })
$bootstrap = @'
import runpy
import sys

count = int(sys.argv[1])
sys.path[:0] = sys.argv[2:2 + count]
del sys.argv[1:2 + count]

import typing_extensions
import torch
import torchvision
from torchvision.ops import nms

print(f"Build runtime: torch {torch.__version__}, torchvision {torchvision.__version__}", flush=True)
print(f"Torch loaded from {torch.__file__}", flush=True)
if torch.version.cuda is not None:
    print("CUDA libraries will be included. Use the CPU wheels in edge/requirements.txt for the CPU release.", flush=True)
nms(torch.tensor([[0., 0., 1., 1.]]), torch.tensor([1.]), .5)

# PySide6 6.8 may insert typing.Self on Python 3.10. The analysis children
# need the supported typing_extensions definition before their Qt imports.
from PyInstaller.isolated import Python as IsolatedPython

original_enter = IsolatedPython.__enter__

def prepare_typing():
    import typing_extensions

def enter_with_typing(self):
    result = original_enter(self)
    self.call(prepare_typing)
    return result

IsolatedPython.__enter__ = enter_with_typing
runpy.run_module("PyInstaller", run_name="__main__")
'@
New-Item -ItemType Directory -Force -Path $build | Out-Null
$bootFile = Join-Path $build "pyinstaller_bootstrap.py"
[System.IO.File]::WriteAllText($bootFile, $bootstrap, (New-Object System.Text.UTF8Encoding $false))
$name = if ($Console) { "Fall-JEPA-Edge-Debug" } else { "Fall-JEPA-Edge" }
$displayMode = if ($Console) { "--console" } else { "--windowed" }
if ($Console) { $dist = $build }
if ($OutputDirectory) {
    $dist = [System.IO.Path]::GetFullPath($OutputDirectory)
}
$work = Join-Path $build "pyinstaller/$name"
$models = Join-Path $algorithm "models"
$clip = Join-Path $models "F42_clip.onnx"
$head = Join-Path $models "F42_head.onnx"
$detector = Join-Path $models "person_ssdlite320.pth"
if (-not (Test-Path -LiteralPath $detector -PathType Leaf)) {
    $detector = Join-Path $algorithm "weights/person_ssdlite320.pth"
}
foreach ($required in @($clip, $detector)) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        throw "Missing F42 runtime model: $required"
    }
}
$modelData = @("--add-data", "$clip;edge/models", "--add-data", "$detector;edge/models")
if (Test-Path -LiteralPath $head -PathType Leaf) {
    $modelData += @("--add-data", "$head;edge/models")
}

Push-Location -LiteralPath $workspace
try {
    $args = @(
        "--noconfirm", "--onedir", $displayMode, "--name", $name,
        "--paths", $workspace, "--paths", $algorithm,
        "--distpath", $dist, "--workpath", $work, "--specpath", $work,
        "--runtime-hook", (Join-Path $project "pyinstaller_runtime_hook.py"),
        "--add-data", "$project/config.example.json;edge",
        "--add-data", "$workspace/common/contracts/json-schema;common/contracts/json-schema",
        "--add-data", "$workspace/common/contracts/enums;common/contracts/enums",
        "--add-data", "$workspace/common/contracts/asyncapi;common/contracts/asyncapi",
        "--collect-binaries", "onnxruntime",
        "--collect-all", "cv2",
        "--exclude-module", "scipy",
        "--exclude-module", "pandas", "--exclude-module", "matplotlib", "--exclude-module", "IPython",
        "--exclude-module", "transformers", "--exclude-module", "tensorflow",
        "--exclude-module", "sklearn", "--exclude-module", "tensorboard",
        "--exclude-module", "pyarrow",
        "--exclude-module", "torch.utils.viz",
        "--exclude-module", "pytest",
        "--exclude-module", "onnxruntime.transformers", "--exclude-module", "pkg_resources",
        (Join-Path $project "launch.py")
    )
    $args = $modelData + $args
    $pathArguments = @()
    foreach ($dependency in $dependencies) {
        $pathArguments += @("--paths", $dependency)
    }
    $args = $pathArguments + $args
    & $Python $bootFile $dependencies.Count @dependencies @args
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
