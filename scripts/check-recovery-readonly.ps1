param([string]$Python = '.venv314/Scripts/python.exe')
$ErrorActionPreference = 'Stop'
$gazeIdentity = [Security.Principal.WindowsIdentity]::GetCurrent()
try {
    $gazePrincipal = [Security.Principal.WindowsPrincipal]::new($gazeIdentity)
    if (-not $gazePrincipal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw 'Open an administrator PowerShell outside Codex, then run this read-only check.'
    }
} finally {
    $gazeIdentity.Dispose()
}
Push-Location (Split-Path $PSScriptRoot -Parent)
try {
    $gazeReport = Join-Path (Get-Location).Path ('work/wfp-guard-manual-' + [guid]::NewGuid().ToString('N') + '.json')
    if (Test-Path -LiteralPath $gazeReport) { throw 'Existing evidence is preserved.' }
    & $Python scripts/check_wfp_guard.py --read-only-native-check --report $gazeReport
    $gazeResult = $LASTEXITCODE
    Write-Output ('Report: ' + $gazeReport)
    if ($gazeResult -ne 0) {
        throw 'Read-only guard check did not pass. Windows settings were not written. Preserve the report.'
    }
} finally {
    Pop-Location
}
