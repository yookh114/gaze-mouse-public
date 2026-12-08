# All installation, registry and shortcut operations are mocked in this subprocess.
param([string]$Root, [string]$Scenario, [string]$Mode = 'local')
$ErrorActionPreference = 'Stop'
$global:GazeInstallerFixture = @{
    Root = (Resolve-Path -LiteralPath $Root).Path
    Scenario = $Scenario
    Installed = $false
    RegistrationRetained = $false
    InstallPath = ''
    Calls = [Collections.Generic.List[string]]::new()
    Menu = Join-Path ([Environment]::GetFolderPath('Programs')) 'Gaze Mouse'
    DefaultInstall = Join-Path $env:LOCALAPPDATA 'Programs/GazeMouse'
}
if ($Mode -eq 'ci') {
    $env:RUNNER_TEMP = Join-Path $Root 'ci-temp'
    New-Item -ItemType Directory -Path $env:RUNNER_TEMP | Out-Null
} else {
    Remove-Item Env:RUNNER_TEMP -ErrorAction SilentlyContinue
}
function Test-Path {
    param($LiteralPath, $PathType)
    $fixture = $global:GazeInstallerFixture
    if ($LiteralPath -like 'HK*:\*') {
        if ($LiteralPath -notlike '*\{E73071C6-152F-4A7B-885F-7448677A4DDA}_is1') {
            throw 'Unrelated registry query'
        }
        return $LiteralPath -like 'HKCU:\Software\Microsoft\*' -and
            ($fixture.Installed -or $fixture.RegistrationRetained -or $fixture.Scenario -eq 'existing-registration')
    }
    if ($LiteralPath -eq $fixture.Menu -or $LiteralPath.StartsWith($fixture.Menu + '\')) {
        return $fixture.Installed -or $fixture.Scenario -eq 'existing-shortcuts'
    }
    if ($LiteralPath -eq $fixture.DefaultInstall) { return $fixture.Scenario -eq 'existing-directory' }
    Microsoft.PowerShell.Management\Test-Path @PSBoundParameters
}
function Get-Process {
    param($Name, $ErrorAction)
    if ($global:GazeInstallerFixture.Scenario -eq 'existing-process') { [pscustomobject]@{Name = 'GazeMouse'} }
}
function Get-Item {
    param($LiteralPath, [switch]$Force)
    $fixture = $global:GazeInstallerFixture
    $linked = switch ($fixture.Scenario) {
        'linked-installer' { Join-Path $fixture.Root 'installer/GazeMouse-Setup-Test.exe' }
        'linked-checksum' { Join-Path $fixture.Root 'installer/GazeMouse-Setup-Test.exe.sha256' }
        'linked-trial-ancestor' { Join-Path $fixture.Root 'work' }
        'linked-uninstaller' { if ($fixture.InstallPath) { Join-Path $fixture.InstallPath 'unins000.exe' } }
    }
    if ($linked -and $LiteralPath -eq $linked) {
        return [pscustomobject]@{Attributes = [IO.FileAttributes]::ReparsePoint}
    }
    Microsoft.PowerShell.Management\Get-Item @PSBoundParameters
}
function Get-ItemProperty {
    param($LiteralPath)
    $path = $global:GazeInstallerFixture.InstallPath
    if ($global:GazeInstallerFixture.Scenario -eq 'wrong-registration') { $path = Join-Path $Root 'other' }
    [pscustomobject]@{InstallLocation = $path + '\'}
}
function New-Object {
    param($ComObject)
    if ($ComObject -ne 'WScript.Shell') { throw 'Unexpected COM request' }
    $shell = [pscustomobject]@{}
    $shell | Add-Member ScriptMethod CreateShortcut {
        param($Path)
        $target = Join-Path $global:GazeInstallerFixture.InstallPath 'GazeMouse.exe'
        if ($global:GazeInstallerFixture.Scenario -eq 'wrong-shortcut') { $target += '.wrong' }
        [pscustomobject]@{
            TargetPath = $target
            Arguments = $(if ($Path.EndsWith('Gaze Mouse.lnk')) { '' } else { '--preview' })
        }
    }
    $shell
}
function Start-Process {
    param($FilePath, $ArgumentList, $WindowStyle, [switch]$PassThru, [switch]$Wait)
    $fixture = $global:GazeInstallerFixture
    if ($WindowStyle -ne 'Hidden' -or -not $PassThru -or -not $Wait) { throw 'Unexpected process flags' }
    if ($FilePath.EndsWith('GazeMouse-Setup-Test.exe')) {
        $fixture.Calls.Add('install')
        $fixture.InstallPath = ($ArgumentList | Where-Object { $_.StartsWith('/DIR=') }).Substring(5).Trim('"')
        $relative = [IO.Path]::GetRelativePath($fixture.Root, [IO.Path]::GetFullPath($fixture.InstallPath))
        if ([IO.Path]::IsPathRooted($relative) -or $relative.StartsWith('..') -or $relative -eq '.') {
            throw 'Fixture installation target escaped its owned directory'
        }
        Copy-Item -LiteralPath (Join-Path $fixture.Root 'payload') -Destination $fixture.InstallPath -Recurse
        $fixture.Installed = $true
        if ($fixture.Scenario -ne 'missing-uninstaller') {
            [IO.File]::WriteAllText((Join-Path $fixture.InstallPath 'unins000.exe'), 'mock, never executed')
        }
        [IO.File]::WriteAllText((Join-Path $fixture.InstallPath 'unins000.dat'), 'mock')
        if ($fixture.Scenario -eq 'changed-payload') {
            [IO.File]::WriteAllText((Join-Path $fixture.InstallPath 'GazeMouse.exe'), 'changed')
        }
        if ($fixture.Scenario -eq 'extra-payload') {
            [IO.File]::WriteAllText((Join-Path $fixture.InstallPath 'unexpected.dll'), 'extra')
        }
        return [pscustomobject]@{ExitCode = $(if ($fixture.Scenario -eq 'setup-exit') { 5 } else { 0 })}
    }
    if ($FilePath -ne (Join-Path $fixture.InstallPath 'unins000.exe')) { throw 'Unexpected executable' }
    $fixture.Calls.Add('uninstall')
    if ($fixture.Scenario -eq 'uninstall-exit') { return [pscustomobject]@{ExitCode = 5} }
    $target = (Resolve-Path -LiteralPath $fixture.InstallPath).Path
    $relative = [IO.Path]::GetRelativePath($fixture.Root, $target)
    if ([IO.Path]::IsPathRooted($relative) -or $relative.StartsWith('..') -or $relative -eq '.') {
        throw 'Fixture cleanup target escaped its owned directory'
    }
    Remove-Item -LiteralPath $target -Recurse -Force
    $fixture.Installed = $false
    $fixture.RegistrationRetained = $fixture.Scenario -eq 'registration-residue'
    [pscustomobject]@{ExitCode = 0}
}
$passed = $false
$message = ''
try {
    $arguments = @{
        InstallerDirectory = Join-Path $Root 'installer'
        PackageDirectory = Join-Path $Root 'payload'
    }
    if ($Mode -eq 'local') { $arguments.AllowLocalInstallTrial = $true }
    & (Join-Path $Root 'scripts/verify-installer.ps1') @arguments
    $passed = $true
} catch { $message = $_.Exception.Message }
$reports = @(Get-ChildItem -LiteralPath (Join-Path $Root 'work') -Filter report.json -File -Recurse -ErrorAction SilentlyContinue)
$body = if ($reports.Count -eq 1) { Get-Content -LiteralPath $reports[0].FullName -Raw | ConvertFrom-Json } else { $null }
Write-Output ('FIXTURE_RESULT=' + (@{
    succeeded = $passed
    message = $message
    calls = $global:GazeInstallerFixture.Calls.ToArray()
    report = $body
} | ConvertTo-Json -Depth 6 -Compress))
