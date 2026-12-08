param(
    [string]$Python = '.venv314/Scripts/python.exe',
    [string]$PackageDirectory = '',
    [switch]$KeepBuildWork,
    [int]$MaxPackageFolders = 8
)
$ErrorActionPreference = 'Stop'
Push-Location (Split-Path $PSScriptRoot -Parent)
try {
    if (-not (Test-Path -LiteralPath 'models/face_landmarker.task')) {
        throw 'Run scripts/download_model.py first.'
    }
    $buildArguments = @('scripts/build.py')
    if ($PackageDirectory) {
        $buildArguments += @('--package-directory', $PackageDirectory)
    }
    $buildArguments += @('--max-package-folders', $MaxPackageFolders)
    if ($KeepBuildWork) { $buildArguments += '--keep-build-work' }
    & $Python @buildArguments
    if ($LASTEXITCODE -ne 0) { throw 'Application build failed.' }
    if ($PackageDirectory) {
        Write-Host "Built $PackageDirectory/GazeMouse.exe"
    } else {
        Write-Host 'Built dist/GazeMouse/GazeMouse.exe'
    }
} finally {
    Pop-Location
}
