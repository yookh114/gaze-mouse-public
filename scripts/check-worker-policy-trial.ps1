param(
    [switch]$AllowSuspendedWorkerTrial,
    [switch]$AllowNetworkPolicyTrial,
    [switch]$AllowLocalhostPolicyTrial,
    [string]$PackageDirectory,
    [string]$OutputDirectory
)
$ErrorActionPreference = 'Stop'
if ($AllowNetworkPolicyTrial -and $AllowLocalhostPolicyTrial) {
    throw 'Public and localhost trials require separate approvals and must not be combined.'
}
if (-not $AllowSuspendedWorkerTrial) {
    throw 'Explicit approval is required for temporary profile/copy RX/four filters and a never-resumed worker.'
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
if (-not $PackageDirectory) {
    $PackageDirectory = if ($AllowLocalhostPolicyTrial) {
        Join-Path $gazeRoot 'dist/portable/native-preview-20261017-02/GazeMouse'
    } else {
        Join-Path $gazeRoot 'dist/upstream-licenses-preview-20261004/GazeMouse'
    }
}
if (-not $OutputDirectory) {
    $OutputDirectory = Join-Path $gazeRoot ('work/worker-policy-trial-' + [guid]::NewGuid().ToString('N'))
}
$gazeSource = Join-Path $gazeRoot 'src'
$gazeScript = Join-Path $PSScriptRoot 'check_worker_policy_trial.py'
# Isolated stdlib-only startup; pass the run name as data for legacy quoting.
$gazeBootstrap = 'import runpy, sys; sys.path[:0] = [sys.argv.pop(1), sys.argv.pop(1)]; runpy.run_path(sys.argv.pop(1), run_name=sys.argv.pop(1))'
$gazeArguments = @('--allow-suspended-worker-trial', '--package-directory', $PackageDirectory, '--output-directory', $OutputDirectory)
if ($AllowNetworkPolicyTrial) {
    # This distinct opt-in adds fixed TCP/UDP v4/v6 probes and read-only event queries.
    # It does not grant camera/network capabilities or change WFP collection settings.
    $gazeArguments += '--allow-network-policy-trial'
}
if ($AllowLocalhostPolicyTrial) {
    # New approval: webcam-only token, four owned filters and fixed localhost probes.
    # The camera worker stays suspended; no camera, inference, public address or global option.
    $gazeArguments += '--allow-localhost-policy-trial'
}
& $gazePython -I -S -c $gazeBootstrap $gazeSource $PSScriptRoot $gazeScript __main__ @gazeArguments
$gazeResult = $LASTEXITCODE
Write-Output ('Report: ' + (Join-Path $OutputDirectory 'report.json'))
if ($gazeResult -ne 0) {
    throw 'Trial failed. Preserve report, copied files and protected metadata. Do not blindly delete rules, ACLs or profiles.'
}
