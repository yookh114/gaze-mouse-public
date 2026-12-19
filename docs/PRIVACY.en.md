# Tracking runtime privacy validation on hold

**English** · [한국어](PRIVACY.md)

This document is a dated log. Each section records the state at its date, and the sections
near the top are the most recent.

## Optional personal gaze training (2026-11-08 source)

Personal training saves eye position, head rotation, face size, the face position in the
video, and target coordinates to the local `personal-training` folder only after a separate
consent to collect and store them. It is an optional feature, separate from regular tracking,
default calibration and accuracy statistics. Video is not saved, and samples and models are
not sent to Jev or any external server. On cancel, partial data is kept, and raw samples can
be removed with a dedicated delete menu. Limits of at most 5 files of 4 MB each, exclusion
from Git and from releases, and strict reading of stored data apply.
[Exact storage scope](PERSONAL-TRAINING.md).

No real user samples have been collected and no installed build has been updated yet. The
existing state, in which full runtime network privacy validation is not complete, remains.

## Local camera preview (2026-10-27 source)

So that the user can check the real video and eye detection state during a camera test, the
video from the same inference callback is scaled down to at most 320×180 and 8 frames per
second and shown in a local window. No second camera stream and no non-isolated inference is
started. Each JPEG is at most 32 KiB and is passed only as a separate preview message from the
worker → the authenticated protection helper → the GUI. The 4096-byte contract for numeric
observations is unchanged.

Preview video and eye features are not saved to Jev requests, diagnostic reports, logs or
files. Local storage of numeric samples is allowed only with the separate personal training
consent above. The latest frame at each stage is kept only in memory and cleared on stop or
cleanup, and the GUI also clears the display when hidden or delayed. The elevated helper
checks only a bounded number of bytes and the JPEG header, and does not run a native video
decoder. This feature does not mean network privacy validation of the full runtime is
complete.

During the preview, input is paused and test blink/wink candidates are discarded. Video
support requires the new main app, worker and protection helper, and updating an existing
installed build needs separate approval.

## Experimental run blocks lifted (2026-10-23)

At the user's explicit request for real camera and input tests and for lifting the
development blocks, `CAMERA_PRIVACY_BLOCK`, `NATIVE_POLICY_ACTIVATION_BLOCK` and
`PROTECTION_HOST_ACTIVATION_BLOCK` were cleared in the latest source. This is not an automatic
update of existing executables or a privacy validation pass. The "block kept" entries further
down are records of their dates and must not be read as the current source defaults.

In-app consent (cancel by default), fixed protection paths, tokens and peer authentication, a
camera-only AppContainer, matching against the actually owned policy, and worker exit and
cleanup checks all remain. Creating new profiles, RX permissions or policies needs separate
in-app consent, and installation needs separate approval and UAC. Existing Windows Firewall
and global security settings are not turned off. Unvalidated facts are also shown in the setup
consent window. `network_privacy_verified` and release acceptance are false.

From a real OpenCV device, 12 frames at 1280×720 were received and it exited normally. A real
SendInput 12 px move and return, and right/left press and release received by a dedicated
target window, were also confirmed. Each was a separate limited test, not a pass for
MediaPipe gaze inference, wink click, 44 px accuracy, FPS, latency or 10-minute reading.

## Localhost blocking and cleanup check for owned rules (2026-10-19)

A limited test of a newly and explicitly approved camera-only isolation and 4 non-persistent
rules for its SID passed. For TCP and UDP on localhost IPv4 and IPv6, one drop by the exact
owned CONNECT rule was confirmed for each. TCP returned 10013 access denied, and a "sent"
return value for UDP was not counted as success.
The original administrator owner confirmed that the worker and pipe exited, that the owned
rules, temporary profile and test RX permissions were removed, and that no OS residue
remained (mapping, storage, ACL for that SID). The test copy and evidence are kept.
[Actual results and scope](CAMERA-NETWORK-POLICY-DESIGN.md).

The existing firewall, global logging options and original permissions were not changed, and
no capture, MediaPipe, Jev, mouse input or external address test was done. This localhost
result does not replace passes for real inference, external or proxy paths, protection and
abnormal-exit recovery during a run, source trust, or user performance. CAMERA_PRIVACY_BLOCK,
the native activation block and network_privacy_verified=false remain.

## Current status (2026-10-18)

`CAMERA_PRIVACY_BLOCK` remains. A source-built MediaPipe DLL was produced, and in a temporary
isolation with no network or camera capability, inference callbacks for 30 black images and
the actually loaded hash were confirmed. This is not a network privacy pass for the app path
that processes a real face with camera-only permissions.

In the approved administrator localhost test, IPv4/IPv6 TCP and UDP baselines on the normal
host and the isolation token were confirmed, but isolated TCP timed out and UDP returned
"sent", and all existing WFP records in the exact scope were no_matching_drop/0. A successful
send return value or a timeout alone is not taken as proof of blocking or leaking. Full Job
exit, removal of the temporary profile and RX permissions, and no OS residue in the given scope
were confirmed. In an additional approved read, the existing collection option was 1 and
keywords was 0, and the values were not changed.
[Report and limits of the observation](NETWORK-PROBE.md).

Installer preview 02 also passed a real install, a check without capture, and an uninstall,
but this does not replace a pass for privacy or real gaze and input. The camera, MediaPipe
and real input were not used in this install test.
`network_privacy_verified` and `release_acceptance_verified` are false.
No feature that sends camera video or screen captures to Jev was added, and Jev remains a
helper for choosing among UI candidates.

Below are historical records as of each date. Earlier pending approvals or test results must
not be read as a full current pass, and any new system setting change or test confirms its
specific scope separately.

## 2026-10-02: Local target window and legacy synthetic path blocked

The target window does not start the camera, credentials, Jev or SendInput. It records locally
only anonymous selection results from its own UI and the time and a hash of target size and
layout; it does not save gaze or click coordinates, video, face data or keys.
Mouse and keyboard checks are not marked as a real gaze pass, and attribution of the source is
not independently confirmed. [Measurement and retention boundaries](TARGET-TEST.md). Only the
automated Qt tests and a smoke test of the setup window have been confirmed.

The earlier `verify_tracking_runtime.py` had no inference block for a standalone normal run,
and this was fixed. The profile SID and a capability-free current token are checked before
importing MediaPipe, and an aggregate report without earlier child evidence is not accepted as
a new check pass. Existing results are kept as past evidence.
In this step: no real MediaPipe inference, capture, Jev, public network traffic, real input or
Windows setting change. The original capture gate and full privacy approval stay false, and an
external guardian check and a separate change approval remain pending.

## 2026-10-02: Settings recovery watcher independent of the completion goal

Work continues because the user asked to aim for completion. When a temporary diagnostic
parent is forcibly terminated, `finally` alone cannot recover, so a separate recovery watcher
process was added. Mock settings and real subprocess termination tests passed, and read-only
setup and exit without writing real Windows settings were also confirmed. However, the latest
native check, which added a Job independence check, failed.
Independence is not accepted from the earlier setup success alone, and the run is blocked
before any setting change.

The current Codex runtime puts even the helper into its termination Job, so this is not
released or escaped, and administrator policy is not changed.
[A separate read-only check by the user](RECOVERY-CHECK.md) is needed.
Approval to add the permission-block log category is also still pending. No writes to the real
category or general collection values; no camera, MediaPipe, Jev, external network test or real
input. Capture block and full privacy approval stay false.
Recovery is not guaranteed if the watcher is also terminated, or if power or Windows services
stop.

## 2026-10-02: Separating the collection switch from the permission-block log category

The user-approved temporary collection and recovery diagnostic was run. The real collection
value was already 1 and was confirmed to still be 1 after exit, so the collection switch was not
written. There are still no UDP block events, and `passed=false`. An additional read-only check
confirmed that the AppContainer permission-block log category is off. Whether this is the cause
is not settled yet, and separate approval for a test that adds this category is being requested.
Firewall rules, loopback exemptions and existing folder permissions were not changed.

A durable journal of the original values, per-option recovery and re-query, checks for partial
failure and interruption, and a bounded judgment of permission-block events were added. The
additional category change was only mock-tested and not actually run.
Removal of the new temporary profile and RX permissions and no residue in the given scope were
confirmed; no real camera, MediaPipe, Jev or input.
The general capture block and `network_privacy_verified`/`camera_capture_authorized=false`
remain. [Report, approval boundaries and recovery limits](NETWORK-PROBE.md). Below are records of
earlier steps.

## 2026-10-02: Checking the profile's localhost exemption and a UDP evidence tool

Before starting the isolated worker, the app checks read-only that the profile has no localhost
network exemption. If an exemption is found or the query fails, it does not start, and existing
policies and other apps' settings are not changed.
In the source's capture-blocked session, the check, exit and profile/RX cleanup were also
confirmed.

The policy of not counting a UDP timeout as a successful block remains. The optional
`--wfp-drop-check` only queries existing Windows block events for the test helper. It is used as
block evidence for that test only when the exact profile SID, time window, public DNS
destination, UDP 53 and an outbound drop all match.
A failed query, old events, another app's events or the inbound direction are not evidence. Raw
records are not saved, and an administrator read-only query was also run after approval. The
matching UDP drop was not found, so the state stays unvalidated. Handling of the line break
before netsh's XML was also fixed using real output.
Profile/RX removal and cleanup in the given scope were confirmed, and firewall and event
collection settings were not changed.
The general capture block and `network_privacy_verified`/`camera_capture_authorized=false`
remain. [Current network measurement and next checks](NETWORK-PROBE.md). The entries below are
historical records by date.

## 2026-10-01 13:00: Camera access permission fix

In an explicitly approved 5-second OpenCV comparison in the normal environment, 1280×720 frames
were received and it exited at 2988 ms. Only the count and resolution were reported; no
MediaPipe, Jev, real input, or saving or sending of video.
Adding the camera device class SID to the existing name-based webcam SID also made creating and
closing the source inside the isolation succeed.
Both SIDs are webcam-only, with no network or microphone permission. The exact set and active
state are verified, and the run stops on wrong permissions. [Evidence and scope](APPCONTAINER-PROBE.md).
After the fix, an OpenCV-only isolated test also received 161 frames at 1280×720.
Process, pipe and reader exit and removal of the new profile/RX permissions were confirmed, and
no real video was saved or sent. `work/camera-device-fixed-20261001-1320.json`.
This result alone does not approve full network validation or real gaze input, and the app's
capture block remains.

## 2026-10-01: Jev response size and total wait limits

The synchronous call interface is kept, but the asynchronous HTTP request runs in an owned
background worker. The 500 ms selection limit and the 5-second fixed connection test limit
include waiting for headers and body, and raw responses are not saved.
Only uncompressed JSON of 32 KiB or less is accepted, and large bodies, delays, compression and
nested errors are handled as sanitized errors. Candidate and confidence checks, discarding stale
responses, and the policy of sending input only after the user confirms all remain.

Slow native DNS cannot be interrupted. After the wait is cancelled its result is discarded, and
exit of the app's daemon worker does not wait for DNS to finish. This does not mean the OS DNS
request itself ends immediately.
[AnyIO cancellation contract](https://anyio.readthedocs.io/en/stable/api.html#anyio.to_thread.run_sync).
A physical 500 ms upper bound on every network cleanup has not been proven, and the UI's separate
fallback remains.
This check used only a fixed mock transport and DNS, not the real Jev API, a stored key or the
camera.
The release self-test's jev_offline_verified only means a mock API succeeded; it is not
validation of the real service.

## 2026-10-01: Separating enumeration success from source access denial

A metadata diagnostic without capture was added in an approved temporary isolation. One camera
is enumerated in both the normal and isolated environments, and a separate source create/close
check inside the isolation returns native `0x80070005` access denied.
This narrows the failure to device enumeration versus source use; it does not verify real frames
or the detailed permission cause.
A source check with a normal token was confirmed to be blocked by the self-isolation gate with
code 3000.

No frame start, read, save or send, and no MediaPipe, Jev, real input or network test. The
requested source check also ran only under a 6-second run limit and owned Job cleanup, and no
residue of the new profile/RX permissions or in the given scope was confirmed. Original
permissions, the firewall and earlier session permissions were not changed.
The summary contains only the device count, raw native exit codes and cleanup state, and no
device names or paths.
The general capture block and network_privacy_verified/camera_capture_authorized=false remain.
A non-isolated OpenCV-only comparison of up to 5 seconds is awaiting approval and was not run.
[Final report and diagnostic limits](APPCONTAINER-PROBE.md).

## 2026-10-01: Camera-only isolation check and entry point verification

A policy that requests only `webcam`, with no network capability, was added. Before resuming the
created child, the app checks whether it is in an AppContainer, the exact capability SIDs and
their active state, and the profile SID.
The real camera and the worker's synthetic inference entry points also initialize native
libraries only after verifying their own token. Removing the capture block constant alone does
not allow non-isolated tracking.

With the user's approval, an OpenCV-only device check of up to 10 seconds was run inside the
isolation. Both MSMF and DirectShow failed to open, with 0 frames received. Windows camera
permission values were all Allow, the device was healthy, and the app's camera index was 0.
Whether the isolation constraints are the cause is not settled without a non-isolated
comparison. No video or face data was saved or sent, and no MediaPipe, Jev or mouse input.
Removal of the profile/RX permissions and no residue in mapping, storage folders and the test
root DACL were confirmed.
Report: `work/camera-device-backends-20261001-0315.json`.

Access denial for IPv4 TCP under the camera-only policy was confirmed, but UDP got a response in
the normal environment and timed out in the isolated environment. This is not counted as
evidence of outbound blocking itself.
There was also no host IPv6 route, so it could not be verified. Full network and real-use
approval is false, and the general app's capture block remains. A non-isolated OpenCV-only
comparison check of up to 5 seconds is awaiting separate approval.

`--self-test` checks the model SHA256, UIA, worker file presence, and a fixed mock Jev response
and backend.
It does not use the real API or a stored key, and does not run the camera or MediaPipe.
Inference must be checked only in a separate approved isolation diagnostic. Raw requests and
responses, frames and face features are not included in this summary report. No firewall changes.

## 2026-10-01: Background session connected, capture block kept

CameraSession was connected to the general UI. Setup after lifting the capture block was
implemented to first get user consent limited to this app launch and to create only a new copy,
profile and RX permissions. Cancel is the default, and the consent is not saved to the settings
file. In the current blocked state, neither setup nor the consent window starts.
Setup, cancel, restart and closing the window are asynchronous, and the related permissions and
profile are removed after exit and pipe cleanup are confirmed.
If confirmation fails, input and restart are blocked and a record is kept. Cleanup of an earlier
session is not retried automatically.

This time the user approved a test of the temporary isolation and capture-blocked session. On the
new session path of both the source and the final release executable, the token, capture block,
exit, pipe and profile/RX removal were confirmed. No residue was observed in the related mapping,
storage folders and test root DACL in the same user environment, and the copies and reports were
kept.
No real capture, MediaPipe inference, network check, external API, real input or firewall change.
This does not mean all network traffic on the new path is blocked or that camera access succeeds.
`camera_capture_authorized` and `network_privacy_verified` are false and the block is not lifted.
[New test commands and results](APPCONTAINER-PROBE.md).

## 2026-09-30: Shared isolation setup code, capture block kept

An IsolationWorkspace that owns a new runtime copy, profile and RX permissions was added inside
the app and shared with the capture-blocked diagnostic. Original folder permissions are not
changed, and the location and file ID of cleanup targets are rechecked. In this change, a new
Windows profile/ACL test was not run because there was no separate approval response. Real
isolation validation success is not claimed from mock failure and cleanup checks alone.
Automatic setup in the general UI, real inference, the camera and full network validation are not
complete.
The capture block and camera_capture_authorized/network_privacy_verified: false remain.

## 2026-09-30: Prepared AppContainer connected to the real worker run path

The explicitly prepared test copy and profile were connected to CameraWorker and to the
capture-blocked diagnostic of the release EXE.
Creation uses an AppContainer with 0 capabilities, a Job and an explicit handle list, and before
resuming the child, the token's AppContainer status, capability count and SID match are checked.
There is no fallback to a normal run on failure.

With the user's approval, only RX permissions on the temporary profile and copy were created and
removed, and the capture-block response and exit cleanup were confirmed once from the source parent
and 3 times from the release parent. No residue in the profile mapping, storage folders and test
root DACL was observed read-only. No real camera, inference or network check.

Automatic isolation setup in the general UI, real camera access and validation of all network
paths are not complete.
`network_privacy_verified` is false and the camera block remains.
[Test commands, results and limits of the check](APPCONTAINER-PROBE.md).

## 2026-09-30: Real worker lifetime protection and limited environment inheritance

Job assignment of the main CameraWorker at creation, child cleanup when the parent exits
abnormally, cleanup of worker descendants and an environment variable allowlist were
implemented. Interrupted observation streams and stale queue values are also checked.
This is not network isolation or a limit on access to the same user's files. AppContainer
integration is not complete.

`--worker-guard-test` checks only the capture-block response and exit/pipe cleanup, and does not
request MediaPipe inference. In this work, there were no real capture, input or network tests, and
no firewall, profile or ACL changes.
The camera block and `network_privacy_verified: false` remain.
[Run path and test scope](NETWORK-PROBE.md).

## 2026-09-29: Synthetic run in AppContainer succeeded, camera block kept

The user separately approved changing temporary profile and test folder permissions and a
synthetic test inside the isolation.
After confirming access denial for public IPv4 TCP in an AppContainer with 0 capabilities,
MediaPipe 0.10.35 processed 30 black images normally. It was reproduced twice, and the test profile
and extra permissions were cleaned up.
A diagnostic upload failure log was seen, but blocking of all network paths and what would be sent
were not verified.
No firewall change, real camera or real mouse input.

This diagnostic run is separate from the real app worker. The app's tracking block was not lifted,
and `network_privacy_verified` stays false. [Test results and next validation](APPCONTAINER-PROBE.md).

In an additional 10-minute session, the synthetic mode of a copy of the real CameraWorker EXE was
also checked twice in the same isolation. Receipt of JSON observations for 3 black images and normal
exit after the parent's EOF were confirmed. Integration into the main app's run path, real camera
access and blocking of all paths are still unvalidated, so this is not used as grounds for lifting
the camera tracking block.

## 2026-09-23: Process separation, network validation not complete

The real app's camera worker was separated into its own `GazeMouse-CameraWorker.exe` with a limited
local JSON IPC. Video is not included in the IPC, and Jev, key storage and UI libraries are also
excluded from the worker build.
**A separate process alone does not block the network.** The worker run with Python during
development and the packaged EXE are different programs, so they are not assumed to share a policy.

The user specified that this session would continue development only, without firewall changes, so
no rules were changed.
The existing camera blocks in both the main UI and the real camera worker were kept. A successful
integration check of the synthetic worker is not treated as meeting the privacy requirements.
[Detailed boundaries](NETWORK-PROBE.md).

## Official source build attempt without diagnostics (2026-10-11)

With the user's approval, Microsoft C++ Build Tools 2022, Bazel 7.4.1 and a separate MSYS2
environment were prepared, and a CPU DLL build of MediaPipe **v0.10.35** was started. The existing
app's Python 3.14.7, MediaPipe package, EXE and camera/native factory blocks were not changed. The
build tools' choice of Python 3.12 is for a separate source dependency and does not downgrade the
app.

The pinned source commit is `f8ef212d5c962c0e853db7e59d217056b187084b`.
At this tag, the [logging factory](https://github.com/google-ai-edge/mediapipe/blob/v0.10.35/mediapipe/tasks/cc/core/logging/factory/logging_factory.cc)
creates a [dummy logger](https://github.com/google-ai-edge/mediapipe/blob/v0.10.35/mediapipe/tasks/cc/core/logging/tasks_dummy_logger.h),
and that implementation does not process diagnostic events. This is **evidence in the source** that
matches the maintainers' source build guidance; it is not yet a verification of the built DLL's
behavior, all dependencies or real network traffic.
At first the full official `mediapipe_source` target was used. There was no Windows prebuilt DLL in
the source. Later, a `mediapipe_gaze.dll` target that bundles only the image and Face Landmarker C
APIs was added in a separate build copy. The app's algorithms and the original logging factory were
not modified.

Compiler installation exit 0, completed registration, no reboot needed and a valid Microsoft
signature were confirmed, along with the official checksums of Bazel and MSYS2. The new build
cache's LLVM overlay preparation tool was changed to copy instead of link on Windows, and a match of
5 contents and refusal to overwrite existing targets were confirmed. The preparation time limit
needed for copying the large source was also raised from 20 to 600 seconds, and global developer
mode and link permissions were not changed.
CPU image conversion stops when OpenCV is turned off, so a separate official OpenCV 4.12 SDK is
included.
The app's existing `opencv-contrib-python 4.14.0.94` package was not replaced.
Build success, runtime replacement, inference/network validation and lifting the block are not
complete.
Related records are kept in `work/mediapipe-source-build-20261011-25a7/tooling-progress.json` and
the build logs. The existing WFP implementation is also not deleted or changed to validated.

## Official policy check and Python upgrade (2026-09-22)

MediaPipe's [official Privacy Notice](https://github.com/google-ai-edge/mediapipe#privacy-notice)
states that input video, images and text are processed on the device, but performance and usage
metrics are sent to Google. [The maintainer's answer in #6291](https://github.com/google-ai-edge/mediapipe/issues/6291)
says there is no official API to turn off diagnostic collection, and suggests a source build without
diagnostics or blocking network traffic to that host as alternatives. This is the official
description; it does not mean packet contents were verified on this laptop.

So downgrading to 0.10.21, whose logs are quiet, is not by itself declared to meet the privacy
requirements.
The current main development environment is Python 3.14.7 / MediaPipe 0.10.35, and the camera block
stays in place. The existing 3.11 environment and the alternative 0.10.21 experimental environment
are kept.

The next step is a build without diagnostics, or OS-level network blocking for the camera-only
process. The latter must be separated from the Jev HTTPS process and may need a system firewall
change and administrator rights, so it needs separate approval and verification that the block
works. The firewall was not changed in this work.

Jev extended help uses only the information already sent to request selection, action
recommendations, risk warnings and zoom recommendations. Protected elements and roles outside the
allowlist (such as Edit or Document) are also excluded in the HTTP client. Extended help is off by
default behind a separate consent setting, and cannot turn on without the basic Jev consent.

## Earlier run observation

On 2026-09-22, on Windows 11 / MediaPipe 0.10.35, during a blank-image model check, a log of a
failed external diagnostic connection from `portable_clearcut_uploader.cc` was seen.
That check did not open the camera and used only black synthetic images.

## What was and was not confirmed

- The native runtime tried an external connection, and in this run reported a connection failure.
- Whether real video, face features or which fields would be sent was not confirmed.
- Turning Jev off cannot be guaranteed to also turn off MediaPipe's diagnostic traffic.
- The app's Jev HTTP requests are separately limited to sending only candidate names, roles and
  relative positions.
- Related upstream report: [MediaPipe #6291](https://github.com/google-ai-edge/mediapipe/issues/6291).
  This is a reference report and does not replace network validation of this app.

## Current protections

`tracking.CAMERA_PRIVACY_BLOCK` blocked camera start in both the UI and the camera child process.
The UI and gesture synthesis tests remain usable.
No firewall or system settings were changed. After user approval, validation of an alternative
version started in a separate environment, and the default runtime environment and dependency lock
are kept until validation is complete.

`--self-test` is a blank-image diagnostic, separate from the camera block. External diagnostic
requests from the current runtime can occur, so do not describe it as a fully offline check.

## Conditions for lifting the block

1. After installation approval, validate an alternative version or build in a separate environment
   and lock the related dependencies with it.
2. Check the official diagnostic network settings and policy. Environment variables that only hide
   logs are not a solution.
3. Check for external connections in each of model initialization, blank-image inference and
   continuous tracking.
4. Confirm and record that the tracking runtime makes no external network traffic with Jev not in use.
5. Rerun the UI, model, UIA child process and gesture regression tests and the EXE checks.
6. After the conditions above are met, lift the block and run calibration and accuracy tests with the
   user.

Passing the current package or tests is not to be taken as meeting the privacy requirements or as
approval for an official release.

## Initial check of an alternative candidate (2026-09-22)

After user approval, MediaPipe 0.10.21 / NumPy 1.26.4 / OpenCV contrib 4.11.0.86 were installed
separately in `work/privacy-env`. Blank-image inference with the same Face Landmarker model passed,
and there was no Clearcut message in that log.
In an additional 5-minute session, all 74 tests in the candidate environment, a UI run, the
model/UIA/query workers and callback verification of 30 LIVE_STREAM synthetic frames also passed.
Network connection observation and EXE validation in the candidate environment have not been done
yet, so the default dependencies were not replaced and the camera block was not lifted. The absence
of diagnostic messages in the logs alone is not taken to mean the network is disabled.
