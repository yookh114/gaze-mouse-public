#requires -Version 7.0
param(
    [int]$TimeoutSeconds = 45,
    [string]$PackageDirectory = 'dist/GazeMouse',
    [switch]$PreflightOnly
)
$ErrorActionPreference = 'Stop'
if ($TimeoutSeconds -lt 1) { throw 'TimeoutSeconds must be positive.' }
$project = Split-Path $PSScriptRoot -Parent
$packagePath = if ([IO.Path]::IsPathRooted($PackageDirectory)) {
    $PackageDirectory
} else { Join-Path $project $PackageDirectory }
$packagePath = [IO.Path]::GetFullPath($packagePath)
for ($current = [IO.DirectoryInfo]::new($packagePath); $null -ne $current; $current = $current.Parent) {
    if ((Get-Item -LiteralPath $current.FullName -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw 'Linked package directory or ancestor is not allowed.'
    }
}
$package = (Resolve-Path -LiteralPath $packagePath).Path
$privateDirectories = @('profiles', 'calibration_data', 'recordings', 'logs', 'secrets', 'credentials', 'personal-training')
$pending = [Collections.Generic.Stack[string]]::new()
$pending.Push($package)
while ($pending.Count -gt 0) {
    foreach ($item in Get-ChildItem -LiteralPath ($pending.Pop()) -Force) {
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw 'Linked files and directories are not allowed in a package.'
        }
        $relative = [IO.Path]::GetRelativePath($package, $item.FullName).Replace('\', '/').ToLowerInvariant()
        $parts = $relative.Split('/')
        $name = $parts[-1]
        $publicCertificate = $relative -match '(^|/)_internal/certifi/cacert\.pem$'
        if (($parts | Where-Object { $_ -in $privateDirectories }) -or
            $name -in @('profile.json', 'settings.json', 'settings.local.json') -or
            $name -eq '.env' -or $name -like '.env.*' -or $name -like 'calibration*.json' -or
            $name -like 'personal-training*.json' -or $name -like 'personal-model*.json' -or
            ($item.Extension.ToLowerInvariant() -in @('.log', '.pem', '.key') -and -not $publicCertificate)) {
            throw "Private content is not allowed in a package: $relative"
        }
        if ($item.PSIsContainer) { $pending.Push($item.FullName) }
    }
}
foreach ($relative in @('GazeMouse.exe', 'GazeMouse-CameraWorker/GazeMouse-CameraWorker.exe',
    '_internal/models/face_landmarker.task', 'THIRD-PARTY-NOTICES.md', 'LICENSE', 'USER-GUIDE.md')) {
    $artifact = Join-Path $package $relative
    if (-not (Test-Path -LiteralPath $artifact -PathType Leaf)) {
        throw "Incomplete package: missing $relative"
    }
    if ($relative -in @('THIRD-PARTY-NOTICES.md', 'LICENSE', 'USER-GUIDE.md') -and
        (Get-Item -LiteralPath $artifact).Length -eq 0) {
        throw "Empty package notice: $relative"
    }
}
$model = Join-Path $package '_internal/models/face_landmarker.task'
$expectedModel = '64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff'
if ((Get-FileHash -LiteralPath $model -Algorithm SHA256).Hash -ine $expectedModel) {
    throw 'Model checksum mismatch. Do not run this package.'
}
Write-Host 'Package preflight passed: no linked/private content, executables, model checksum, license, user guide and third-party notices.'
if ($PreflightOnly) { return }
$executable = Join-Path $package 'GazeMouse.exe'
$checks = Join-Path $project ('work/package-check-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $checks | Out-Null

function Invoke-PackageCheck([string]$Name, [string]$Arguments) {
    $info = [System.Diagnostics.ProcessStartInfo]::new()
    $info.FileName = $executable
    $info.Arguments = $Arguments
    $info.WorkingDirectory = $package
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $info.Environment['QT_QPA_PLATFORM'] = 'offscreen'
    $process = [System.Diagnostics.Process]::new()
    $process.StartInfo = $info
    try {
        if (-not $process.Start()) { throw "Could not start $Name." }
        $stdout = $process.StandardOutput.ReadToEndAsync()
        $stderr = $process.StandardError.ReadToEndAsync()
        $finished = $process.WaitForExit($TimeoutSeconds * 1000)
        if (-not $finished) {
            # Only the test process and its descendants are stopped on timeout.
            $process.Kill($true)
            $process.WaitForExit()
        }
        [IO.File]::WriteAllText((Join-Path $checks "$Name.stdout.log"), $stdout.GetAwaiter().GetResult())
        [IO.File]::WriteAllText((Join-Path $checks "$Name.stderr.log"), $stderr.GetAwaiter().GetResult())
        if (-not $finished) { throw "$Name timed out. Logs: $checks" }
        if ($process.ExitCode -ne 0) { throw "$Name failed (exit $($process.ExitCode)). Logs: $checks" }
        Write-Host "$Name passed."
    } finally {
        $process.Dispose()
    }
}

Invoke-PackageCheck 'smoke-test' "--smoke-test --data-dir `"$checks/profile`""
Invoke-PackageCheck 'target-test-smoke' "--target-test --smoke-test --targeting direct --report `"$checks/unused-target-report.json`""
if (Test-Path -LiteralPath (Join-Path $checks 'unused-target-report.json')) {
    throw 'Target window smoke must not create a selection-result report without a started test.'
}
$performancePath = Join-Path $checks 'performance-empty.json'
Invoke-PackageCheck 'performance-empty-smoke' "--smoke-test --performance-report `"$performancePath`" --data-dir `"$checks/performance-profile`""
$performance = Get-Content -LiteralPath $performancePath -Raw | ConvertFrom-Json
if ($performance.check_kind -ne 'local-pipeline-performance' -or
    $performance.input_backend -ne 'preview-recording' -or $performance.started -ne $false -or
    $performance.window_complete -ne $false -or $performance.release_acceptance_verified -ne $false -or
    $performance.network_privacy_verified -ne $false -or $performance.received_observations -ne 0 -or
    $performance.gui_observations -ne 0 -or $performance.jev_jobs_started -ne 0) {
    throw 'Performance smoke must produce only an empty preview, never hardware acceptance.'
}
foreach ($series in $performance.source_to_input_submission.PSObject.Properties) {
    if ($series.Value.count -ne 0 -or $null -ne $series.Value.median_ms) {
        throw 'Performance smoke unexpectedly recorded pointer movement.'
    }
}
$reportPath = Join-Path $checks 'self-test.json'
Invoke-PackageCheck 'self-test' "--self-test --report `"$reportPath`""
$report = Get-Content -LiteralPath $reportPath -Raw | ConvertFrom-Json
if ($report.check_kind -ne 'camera-free-self-test' -or $report.model_checksum_verified -ne $true -or
    $report.uia_available -ne $true -or $report.uia_worker_available -ne $true -or
    $report.camera_worker_present -ne $true -or $report.jev_offline_verified -ne $true -or
    $report.mediapipe_inference_requested -ne $false -or
    $report.camera_opened -ne $false -or $report.network_probe_requested -ne $false -or
    $report.real_input_sent -ne $false) {
    throw "Invalid package self-test report: $reportPath"
}
$workerPath = Join-Path $checks 'worker-guard.json'
Invoke-PackageCheck 'worker-guard-test' "--worker-guard-test --report `"$workerPath`""
$worker = Get-Content -LiteralPath $workerPath -Raw | ConvertFrom-Json
if ($worker.check_kind -ne 'blocked-worker-lifecycle' -or
    $worker.worker_guard_available -ne $true -or $worker.privacy_block_observed -ne $true -or
    $worker.worker_stopped -ne $true -or $worker.pipes_closed -ne $true -or
    $worker.camera_capture_authorized -ne $false -or $worker.network_privacy_verified -ne $false -or
    $worker.mediapipe_inference_requested -ne $false -or $worker.real_input_sent -ne $false) {
    throw 'Development preview worker must refuse capture and complete guarded shutdown.'
}
Write-Host "Package checks passed without camera capture, MediaPipe inference or mouse input. Reports: $checks"
