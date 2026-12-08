param(
    [string]$Python = '.venv314/Scripts/python.exe',
    [string]$DataDirectory = 'work/manual-preview'
)
$ErrorActionPreference = 'Stop'
Push-Location (Split-Path $PSScriptRoot -Parent)
try {
    & $Python -m gaze_mouse --preview --no-camera --data-dir $DataDirectory
    if ($LASTEXITCODE -ne 0) { throw 'Preview failed.' }
} finally {
    Pop-Location
}
