$ErrorActionPreference = 'Stop'
$gazeRoot = Split-Path $PSScriptRoot -Parent
$gazePython = Join-Path $gazeRoot 'work/python-3.14.7/python.exe'
if (-not (Test-Path -LiteralPath $gazePython -PathType Leaf)) {
    throw 'The existing base Python runtime is required; nothing will be installed.'
}
$gazeSource = Join-Path $gazeRoot 'src'
$gazeScript = Join-Path $gazeRoot 'scripts/check_job_lifetime.py'
$gazeReport = Join-Path $gazeRoot ('work/job-lifetime-readonly-' + [guid]::NewGuid().ToString('N') + '.json')
# Legacy native argument passing removes embedded quotes; pass the run name as data.
$gazeBootstrap = 'import runpy, sys; sys.path.insert(0, sys.argv.pop(1)); runpy.run_path(sys.argv.pop(1), run_name=sys.argv.pop(1))'
& $gazePython -I -S -c $gazeBootstrap $gazeSource $gazeScript __main__ --read-only-job-check --report $gazeReport
$gazeResult = $LASTEXITCODE
if (-not (Test-Path -LiteralPath $gazeReport -PathType Leaf)) {
    throw 'No report was created. The diagnostic did not reach report generation. No settings were changed.'
}
Write-Output ('Report: ' + $gazeReport)
if ($gazeResult -ne 0) {
    throw 'Job queries were incomplete. No settings were changed. Preserve the report.'
}
