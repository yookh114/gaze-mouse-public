#requires -Version 7.0
param(
    [string]$InstallerDirectory = 'dist/installer',
    [string]$PackageDirectory = 'dist/GazeMouse',
    [switch]$AllowLocalInstallTrial
)
$ErrorActionPreference = 'Stop'
$project = Split-Path $PSScriptRoot -Parent
if (-not $AllowLocalInstallTrial -and -not $env:RUNNER_TEMP) {
    throw 'Use an ephemeral CI runner or explicitly approve -AllowLocalInstallTrial.'
}
function Assert-UnlinkedPath([string]$Path) {
    for ($current = [IO.DirectoryInfo]::new([IO.Path]::GetFullPath($Path)); $null -ne $current; $current = $current.Parent) {
        if ((Get-Item -LiteralPath $current.FullName -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw 'Linked installer, trial path or ancestor is not allowed.'
        }
    }
}
$appId = '{E73071C6-152F-4A7B-885F-7448677A4DDA}_is1'
$registrationKeys = @(
    'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\',
    'HKCU:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\',
    'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\',
    'HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\'
) | ForEach-Object { $_ + $appId }
$menu = Join-Path ([Environment]::GetFolderPath('Programs')) 'Gaze Mouse'
if (($registrationKeys | Where-Object { Test-Path -LiteralPath $_ }) -or
    (Test-Path -LiteralPath $menu) -or
    (Test-Path -LiteralPath (Join-Path $env:LOCALAPPDATA 'Programs/GazeMouse')) -or
    (Get-Process -Name GazeMouse, GazeMouse-CameraWorker -ErrorAction SilentlyContinue)) {
    throw 'Existing Gaze Mouse installation, shortcuts or processes must be preserved.'
}
$installerPath = if ([IO.Path]::IsPathRooted($InstallerDirectory)) {
    $InstallerDirectory
} else { Join-Path $project $InstallerDirectory }
$installers = @(Get-ChildItem -LiteralPath $installerPath -Filter 'GazeMouse-Setup-*.exe' -File)
if ($installers.Count -ne 1) { throw "Expected exactly one preview installer in $installerPath." }
Assert-UnlinkedPath $installers[0].FullName
$checksumPath = $installers[0].FullName + '.sha256'
if (-not (Test-Path -LiteralPath $checksumPath -PathType Leaf)) { throw 'Missing installer SHA256 file.' }
Assert-UnlinkedPath $checksumPath
$installerHash = (Get-FileHash -LiteralPath $installers[0].FullName -Algorithm SHA256).Hash.ToLowerInvariant()
if ((Get-Item -LiteralPath $checksumPath).Length -gt 1024 -or
    [IO.File]::ReadAllText($checksumPath).TrimEnd("`r", "`n") -ine ($installerHash + '  ' + $installers[0].Name)) {
    throw 'Installer SHA256 file does not match its executable and filename.'
}
$source = if ([IO.Path]::IsPathRooted($PackageDirectory)) {
    $PackageDirectory
} else { Join-Path $project $PackageDirectory }
& (Join-Path $PSScriptRoot 'verify-build.ps1') -PackageDirectory $source -PreflightOnly
if (-not $?) { throw 'Source package preflight failed.' }
$expected = @{}
foreach ($file in Get-ChildItem -LiteralPath $source -File -Recurse -Force) {
    $relative = [IO.Path]::GetRelativePath($source, $file.FullName)
    if ($relative -like 'unins000.*') { throw 'Source payload must not contain an uninstaller.' }
    $expected[$relative] = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash
}
$work = Join-Path $project 'work'
if (-not (Test-Path -LiteralPath $work)) { New-Item -ItemType Directory -Path $work | Out-Null }
Assert-UnlinkedPath $work
$trial = Join-Path $work ('installer-check-' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $trial | Out-Null
$parent = if ($AllowLocalInstallTrial) { $trial } else { (Resolve-Path -LiteralPath $env:RUNNER_TEMP).Path }
Assert-UnlinkedPath $parent
$install = if ($AllowLocalInstallTrial) {
    Join-Path $parent 'Installed Gaze Mouse'
} else {
    Join-Path $parent ('GazeMouse-' + [Guid]::NewGuid().ToString('N'))
}
if (Test-Path -LiteralPath $install) { throw "Test install directory already exists: $install" }
$relativeInstall = [IO.Path]::GetRelativePath($parent, [IO.Path]::GetFullPath($install))
if ([IO.Path]::IsPathRooted($relativeInstall) -or $relativeInstall.StartsWith('..') -or $relativeInstall -eq '.') {
    throw 'Installation target must be a new child of the owned trial directory.'
}
foreach ($relative in $expected.Keys) {
    $destination = Join-Path $install $relative
    if ($destination.Length -ge 260 -or [IO.Path]::GetDirectoryName($destination).Length -gt 248) {
        throw 'Trial path exceeds legacy Windows installer limits. Use a shorter project path; do not change Windows policy.'
    }
}
$report = [ordered]@{
    check_kind = 'preview-installer-lifecycle'
    local_trial_explicitly_approved = [bool]$AllowLocalInstallTrial
    installer_sha256 = $installerHash
    installer_checksum_verified = $true
    install_directory = $install
    source_payload_files = $expected.Count
    installed_payload_verified = $false
    registration_verified = $false
    shortcuts_verified = $false
    camera_free_package_checks_passed = $false
    cleanup_verified = $false
    camera_capture_requested = $false
    mediapipe_inference_requested = $false
    network_probe_requested = $false
    real_input_requested = $false
    network_privacy_verified = $false
    release_acceptance_verified = $false
}
$stage = 'install'
$failure = $null
$cleanupFailure = $null
$uninstaller = Join-Path $install 'unins000.exe'
try {
    $setup = Start-Process -FilePath $installers[0].FullName -ArgumentList @(
        '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', "/DIR=`"$install`"",
        "/LOG=`"$(Join-Path $trial 'install.log')`""
    ) -WindowStyle Hidden -PassThru -Wait
    $report.install_exit = $setup.ExitCode
    if ($setup.ExitCode -ne 0) { throw "Preview installation failed (exit $($setup.ExitCode))." }
    if (-not (Test-Path -LiteralPath $uninstaller -PathType Leaf)) {
        throw "Installer did not create an uninstaller: $uninstaller"
    }
    $stage = 'installed_payload'
    & (Join-Path $PSScriptRoot 'verify-build.ps1') -PackageDirectory $install -PreflightOnly
    if (-not $?) { throw 'Installed package preflight failed.' }
    $installedPayload = @(Get-ChildItem -LiteralPath $install -File -Recurse -Force | Where-Object {
        [IO.Path]::GetRelativePath($install, $_.FullName) -notin @('unins000.exe', 'unins000.dat', 'unins000.msg')
    })
    if ($installedPayload.Count -ne $expected.Count) { throw 'Installed payload file count differs from its source.' }
    $report.installed_payload_files = $installedPayload.Count
    foreach ($relative in $expected.Keys) {
        $installedFile = Join-Path $install $relative
        if (-not (Test-Path -LiteralPath $installedFile -PathType Leaf) -or
            (Get-FileHash -LiteralPath $installedFile -Algorithm SHA256).Hash -ne $expected[$relative]) {
            throw "Installed payload differs from the verified source: $relative"
        }
    }
    $report.installed_payload_verified = $true
    $stage = 'registration_and_shortcuts'
    $registrations = @($registrationKeys | Where-Object { Test-Path -LiteralPath $_ })
    if ($registrations.Count -ne 1 -or $registrations[0] -notlike 'HKCU:*') {
        throw 'Expected exactly one per-user installation registration.'
    }
    $registered = Get-ItemProperty -LiteralPath $registrations[0]
    if ([IO.Path]::GetFullPath($registered.InstallLocation).TrimEnd('\') -ine $install) {
        throw 'The application registration points outside the owned trial directory.'
    }
    $report.registration_verified = $true
    $shell = New-Object -ComObject WScript.Shell
    foreach ($name in @('Gaze Mouse', 'Gaze Mouse Preview (no input)')) {
        $shortcutPath = Join-Path $menu ($name + '.lnk')
        if (-not (Test-Path -LiteralPath $shortcutPath -PathType Leaf)) { throw 'Missing installed shortcut.' }
        $shortcut = $shell.CreateShortcut($shortcutPath)
        $arguments = if ($name -eq 'Gaze Mouse') { '' } else { '--preview' }
        if ($shortcut.TargetPath -ine (Join-Path $install 'GazeMouse.exe') -or $shortcut.Arguments -ne $arguments) {
            throw 'Installed shortcut does not match its intended executable and mode.'
        }
    }
    $report.shortcuts_verified = $true
    $stage = 'camera_free_package_checks'
    & (Join-Path $PSScriptRoot 'verify-build.ps1') -PackageDirectory $install
    if (-not $?) { throw 'Installed package verification failed.' }
    $report.camera_free_package_checks_passed = $true
} catch {
    $failure = $_
    $report.failure_stage = $stage
    $report.failure_type = $_.Exception.GetType().FullName
} finally {
    try {
        if (Test-Path -LiteralPath $uninstaller -PathType Leaf) {
            Assert-UnlinkedPath $uninstaller
            $removed = Start-Process -FilePath $uninstaller -ArgumentList @(
                '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', "/LOG=`"$(Join-Path $trial 'uninstall.log')`""
            ) -WindowStyle Hidden -PassThru -Wait
            $report.uninstall_exit = $removed.ExitCode
            if ($removed.ExitCode -ne 0) { throw "Preview uninstallation failed (exit $($removed.ExitCode))." }
        }
        $report.cleanup_verified = -not ((Test-Path -LiteralPath $install) -or
            (Test-Path -LiteralPath $menu) -or
            ($registrationKeys | Where-Object { Test-Path -LiteralPath $_ }))
    } catch {
        $cleanupFailure = $_
        $report.cleanup_failure_type = $_.Exception.GetType().FullName
    }
    $report.passed = $report.camera_free_package_checks_passed -and $report.cleanup_verified -and
        $null -eq $failure -and $null -eq $cleanupFailure
    $reportPath = Join-Path $trial 'report.json'
    $stream = [IO.File]::Open($reportPath, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write)
    try {
        $bytes = [Text.Encoding]::UTF8.GetBytes(($report | ConvertTo-Json -Depth 5))
        $stream.Write($bytes, 0, $bytes.Length)
    } finally { $stream.Dispose() }
    Write-Host "Installer trial report: $reportPath"
}
if ($failure) { throw $failure }
if ($cleanupFailure) { throw $cleanupFailure }
if (-not $report.cleanup_verified) { throw 'Preview uninstallation left trial files, shortcuts or registration. Preserve the report.' }
Write-Host 'Preview installer: payload, shortcuts, camera-free checks and uninstall residue checks passed.'
