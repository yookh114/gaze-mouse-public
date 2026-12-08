param(
    [switch]$AllowTemporaryProfileFilters,
    [string]$OutputDirectory
)
$ErrorActionPreference = 'Stop'
if (-not $AllowTemporaryProfileFilters) {
    throw 'Explicit approval is required for temporary profile/filter changes. No camera or network test is included.'
}
$gazeAdmin = ([Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $gazeAdmin) {
    throw 'Run this limited trial from an administrator PowerShell. No Windows changes have been made.'
}
$gazeRoot = Split-Path $PSScriptRoot -Parent
$gazePython = Join-Path $gazeRoot 'work/python-3.14.7/python.exe'
if (-not (Test-Path -LiteralPath $gazePython -PathType Leaf)) {
    throw 'The existing base runtime is required; nothing will be installed.'
}
if (-not $OutputDirectory) {
    $OutputDirectory = Join-Path $gazeRoot ('work/profile-filter-trial-' + [guid]::NewGuid().ToString('N'))
}
$gazeSource = Join-Path $gazeRoot 'src'
$gazeScript = Join-Path $gazeRoot 'scripts/check_policy_trial.py'
# Isolated stdlib-only startup avoids sitecustomize/editable hooks under elevation.
$gazeBootstrap = 'import runpy, sys; sys.path.insert(0, sys.argv.pop(1)); runpy.run_path(sys.argv.pop(1), run_name=sys.argv.pop(1))'
& $gazePython -I -S -c $gazeBootstrap $gazeSource $gazeScript __main__ --allow-temporary-profile-filters --output-directory $OutputDirectory
$gazeResult = $LASTEXITCODE
Write-Output ('Report: ' + (Join-Path $OutputDirectory 'report.json'))
if ($gazeResult -ne 0) {
    throw 'Trial failed. Preserve the report and protected metadata. Do not blindly delete rules or profiles.'
}
