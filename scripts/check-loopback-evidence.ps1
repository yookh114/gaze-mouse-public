param([switch]$AllowLocalhostEvidenceTrial)
$ErrorActionPreference = 'Stop'
if (-not $AllowLocalhostEvidenceTrial) {
    throw 'Explicit approval is required for the fresh localhost trial and existing WFP record reads.'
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
$gazeSource = Join-Path $gazeRoot 'src'
$gazeScripts = Join-Path $gazeRoot 'scripts'
$gazeScript = Join-Path $gazeScripts 'check_loopback_evidence.py'
# Pass the module name as data; legacy PowerShell must not strip Python quote literals.
$gazeBootstrap = 'import runpy, sys; sys.path[:0] = [sys.argv.pop(1), sys.argv.pop(1)]; runpy.run_path(sys.argv.pop(1), run_name=sys.argv.pop(1))'
& $gazePython -I -S -c $gazeBootstrap $gazeSource $gazeScripts $gazeScript __main__ --allow-temporary-profile --read-existing-wfp-events
if ($LASTEXITCODE -ne 0) {
    throw 'The scoped trial was inconclusive or failed. Preserve its report; do not change firewall or global collection settings.'
}
