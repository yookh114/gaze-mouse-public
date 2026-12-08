# Read-only preflight. This report never authorizes camera capture.
param(
    [string]$Probe = 'dist/network-probe/GazeMouse-CameraProbe/GazeMouse-CameraProbe.exe',
    [string]$Report = 'work/probe-firewall.json'
)
$ErrorActionPreference = 'Stop'
Push-Location (Split-Path $PSScriptRoot -Parent)
try {
    $executable = (Resolve-Path -LiteralPath $Probe).Path
    if ([IO.Path]::GetFileName($executable) -ne 'GazeMouse-CameraProbe.exe') {
        throw 'Only the dedicated synthetic probe executable may be inspected.'
    }
    $result = [ordered]@{
        schema_version = 1
        probe_sha256 = (Get-FileHash -LiteralPath $executable -Algorithm SHA256).Hash
        captured_utc = [DateTime]::UtcNow.ToString('o')
        query_succeeded = $false
        profiles = @()
        matching_outbound_block_rules = 0
        network_privacy_verified = $false
        camera_capture_authorized = $false
        error_code = ''
    }
    try {
        $result.profiles = @(Get-NetFirewallProfile -PolicyStore ActiveStore | ForEach-Object {
            [ordered]@{ name = [string]$_.Name; enabled = ([string]$_.Enabled -eq 'True') }
        })
        $filters = @(Get-NetFirewallApplicationFilter -PolicyStore ActiveStore | Where-Object {
            [Environment]::ExpandEnvironmentVariables([string]$_.Program) -ieq $executable
        })
        foreach ($filter in $filters) {
            $rules = @($filter | Get-NetFirewallRule | Where-Object {
                [string]$_.Enabled -eq 'True' -and
                [string]$_.Direction -eq 'Outbound' -and [string]$_.Action -eq 'Block'
            })
            $result.matching_outbound_block_rules += $rules.Count
        }
        $result.query_succeeded = $true
    } catch {
        # Do not copy raw provider errors, rules or other applications into diagnostics.
        $result.error_code = 'firewall_query_failed'
    }
    $destination = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Report)
    [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($destination)) | Out-Null
    $result | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $destination -Encoding utf8
    if (-not $result.query_succeeded) { throw "Firewall read failed. Report: $destination" }
    Write-Host "Read-only report saved: $destination"
    Write-Host 'Rule counts do not prove coverage or blocked traffic. Camera remains disabled.'
} finally {
    Pop-Location
}
