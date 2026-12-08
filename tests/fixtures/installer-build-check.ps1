param([string]$PackageDirectory, [switch]$PreflightOnly)
$fixture = $global:GazeInstallerFixture
if ($PreflightOnly) {
    if ($fixture.Scenario -eq 'source-preflight' -and $PackageDirectory -eq (Join-Path $fixture.Root 'payload')) {
        throw 'Mock source package rejected'
    }
    return
}
$fixture.Calls.Add('camera-free-checks')
if ($fixture.Scenario -eq 'smoke-failure') { throw 'Mock package check failed' }
