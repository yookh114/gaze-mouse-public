#requires -Version 7.0
param([string]$ArchiveDirectory = 'dist/portable')
$ErrorActionPreference = 'Stop'
$project = Split-Path $PSScriptRoot -Parent
if (-not $env:RUNNER_TEMP) { throw 'Set RUNNER_TEMP to an isolated verification directory.' }
$runnerTemp = (Resolve-Path -LiteralPath $env:RUNNER_TEMP).Path
$archivePath = if ([IO.Path]::IsPathRooted($ArchiveDirectory)) {
    $ArchiveDirectory
} else { Join-Path $project $ArchiveDirectory }
$archives = @(Get-ChildItem -LiteralPath $archivePath -Filter 'GazeMouse-*-Windows-Preview.zip' -File)
if ($archives.Count -ne 1) { throw "Expected exactly one portable preview ZIP in $archivePath." }
$archive = $archives[0]
$checksum = $archive.FullName + '.sha256'
if (-not (Test-Path -LiteralPath $checksum -PathType Leaf)) { throw "Missing checksum: $checksum" }
$line = (Get-Content -LiteralPath $checksum -Raw -Encoding utf8).TrimEnd("`r", "`n")
$match = [regex]::Match($line, '^([a-fA-F0-9]{64})  (.+)$')
if (-not $match.Success -or $match.Groups[2].Value -cne $archive.Name) {
    throw 'Portable checksum record is invalid.'
}
if ((Get-FileHash -LiteralPath $archive.FullName -Algorithm SHA256).Hash -ine $match.Groups[1].Value) {
    throw 'Portable ZIP checksum mismatch.'
}
$extract = Join-Path $runnerTemp ('GazeMouse Portable Check ' + [Guid]::NewGuid().ToString('N'))
if (Test-Path -LiteralPath $extract) { throw "Verification directory already exists: $extract" }
Expand-Archive -LiteralPath $archive.FullName -DestinationPath $extract
& (Join-Path $PSScriptRoot 'verify-build.ps1') -PackageDirectory (Join-Path $extract 'GazeMouse')
if (-not $?) { throw 'Extracted portable package verification failed.' }
Write-Host 'Portable ZIP checksum, extraction, smoke test and self-test passed.'
