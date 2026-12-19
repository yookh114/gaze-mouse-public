# Gaze Mouse user guide

**English** · [한국어](USER-GUIDE.md)

> The app's interface is currently in Korean. Button and menu names in this guide are
> English translations of the Korean labels.

This is an experimental development preview. On 2026-10-23, at the user's request, the
development blocks on camera capture, isolation policy and the protection helper were
removed from the latest source. Privacy, abnormal-exit recovery and gaze accuracy have not
finished validation yet. Installing the protection helper, approving as a Windows
administrator, agreeing to the in-app isolation policy and the runtime checks are all
still required, and control starts separately after the default 18-point calibration.
Do not use an unvalidated build for important actions such as payments or deletions.

This is not an official release. Existing ZIP/EXE builds do not change when the source
changes. The preview commands below deliberately use no camera and no input. A real test
must use the same version of the latest main app, worker and helper. Do not run the app
by turning off Windows Firewall, security features or UAC.

## Default 18-point · manual 9-point · precision 25-point calibration

The optional [personal gaze training](#personal-gaze-training) is separate from the
calibration below. A personal model that was built from one collection of samples, passed
the improvement check and was applied by you is reused on later launches. In that case
you are not asked for the 18 points or head-movement samples every time, but camera
setup and starting control are still separate steps. The per-launch calibration below
applies to the regular calibration model. For the latest installation and real-use
validation status, see the [release record](RELEASE.md).

After opening the app, the first **Start control · 18-point calibration** calibrates 18
positions. Even if an earlier calibration file exists, this launch's default calibration
runs. You look at different points in 6 columns and 3 rows in turn, and the screen shows
the current point number and the total count. When it finishes, check the green position
and press **Start control** to begin real control.

For manual calibration and recalibration, use **Calibration and status → 9-point
calibration**. It computes a new model from 9 points. If the manual 9-point calibration
succeeds, the 18 points are not asked for again in the current launch. Completed
calibration is kept across pause and resume. When you reopen the app or the camera
settings change and a new session starts, the default 18 points run again. The quick
5-point calibration has been removed.

For denser sampling, choose **Calibration and status → Precision calibration · 25 points**.
You look at 25 different positions in a 5×5 grid in turn, and a new model is computed.
You then look at 9 points that were not used for calibration, so the position error is
checked before saving. If the median error at any point is over 44 px, or the P90 is over
88 px, the nearby calibration points are collected again and checked with 9 new
validation points. If the error is still large on the second check, the previous
calibration is kept. When the 25-point calibration succeeds, control is ready to start in
the current launch and the 18 points are not asked for again. After calibration, check
the green gaze indicator first while input is still stopped. The large targets and long
dwell of calibration help also apply. Because more positions are collected it takes
longer, and real accuracy does not necessarily improve. On cancel or failure the previous
file is kept.

### Adaptive 25-point calibration model

With 25 or more independent calibration positions, the adaptive version compares the
existing quadratic model with a more flexible cubic model. The cubic model is used only
when, in a check that predicts each position with all of that position's samples left
out, its score improves by a margin of 15% and 2 px, and the error at the worst position
does not get more than 2 px worse than with the existing model. If the positions are not
spread out enough, the existing model is kept even with many samples. The default
18-point and manual 9-point calibrations keep using the quadratic model. Choosing both
eyes or one eye, and stopping when tracking is lost, stay the same.

After the calibration is saved, the app shows **Internal calibration check: median … px ·
max … px**. This is an internal error predicted with some calibration positions left
out. It is not a measured on-screen selection success rate or real-use error. Real
position accuracy and performance under head and distance changes must be checked
separately.

The new model adds only the model degree and the two check values to the v4 file. Video
and raw face-feature samples are not saved or sent. Existing v2/v3 calibrations are read
without changing their predictions or rewriting the file. Older apps cannot read the new
v4 file, so update the main app, worker and helper together. For what is installed now
and what was checked, see the [build record](RELEASE.md).

On cancel or failure, the new calibration is not saved and the previous file is kept. If
you cancel before the default calibration finishes, the 18 points run again the next time
you start control.

## Personal gaze training

This optional feature builds a model once from your own samples and reuses it, instead
of compensating for head movement every time. Collection takes about 7 minutes; allow
about 10 minutes including the default calibration and setup. Use the same camera and
display settings. Keep the lighting and glasses or contact lenses you normally use.

1. Press **Prepare camera**, then go through the in-app consent and the Windows
   administrator approval yourself.
2. Create a new base model with **Calibration and status → Precision calibration · 25
   points**. When it succeeds, control stays stopped. You do not need to press **Start
   control** to collect samples.
3. In **Personal gaze training → Collect samples · about 7 min**, review what will be
   saved and where, and agree.
4. Keep looking at the dot and, as instructed, turn your head a little or slowly change
   your face position and distance. Keep your eyes on the dot and avoid straining. Finish
   the comparison section too.
5. Review the error summary of the existing and new models. You can apply the new model
   only if it passes the improvement check, and saving and applying are your choice.
   Applying it does not start real mouse control automatically.

Frames with blinks, lost tracking or low confidence are left out of the samples. You can
cancel collection with **F9** or by opening your mouth for 1 second. When you cancel, the
partial data already collected is saved, but nothing is trained or applied and the
existing calibration is kept. With the camera ready and the same calibration still in
place, choose **Resume interrupted sample collection** to skip sections that already have
enough samples. The resumed results are saved to a separate file. Tracking quality is
counted after the first second at each dot, and if there are not enough samples the same
dot is shown once more.

A saved personal model is reused on later launches, so you are not asked for the 18
points or head-movement collection every time. Camera setup and starting control are
separate. When you complete a new regular 9-, 18- or 25-point calibration, the app goes
back to that calibration. You can apply the stored personal model again with **Use saved
personal model**.

**Retrain from saved samples** reuses completed data without the camera. You need the same
screen size and camera as when the samples were collected. Even if the comparison on the
same data keeps improving, that does not newly confirm accuracy on another day, or in
other lighting or posture.

Video, photos and screenshots are not saved, and samples and models are not sent to Jev
or any external server. Numeric samples of eye, head and face position/size, and target
coordinates, are saved by default to `%LOCALAPPDATA%\GazeMouse\personal-training`. The
personal model is saved to `personal-model.json` in the same app data folder and to the
current display and camera calibration file. Raw samples are kept in at most 5 files of
up to 4 MB each, and existing data is not deleted automatically. **Delete saved training
samples** removes only the raw samples and keeps the personal model and error summary.

A result that says the model can be applied means it passed a development comparison
check. It does not guarantee the selection rate on real small buttons or accuracy while
your face moves. Without enough samples or movement, the existing model is kept. If you
move far outside the range that was trained, input stops, so read the notice, return to
the posture and distance you used during collection, and check the green gaze indicator.

## Checking the camera view and eye detection

### Calibration stability fix

User testing reported the cursor jumping a lot even with the head held still, so gaze
calibration was fixed. The oldest v1 calibrations are not reused by the new method.
Existing files are only read and not changed; in the fixed version you need to complete
the default **18-point calibration**, a manual **9-point calibration** or **Precision
calibration · 25 points**. If the calibration points cannot be predicted reliably, saving
is refused. First check that the green gaze indicator stays steadily where you intend.
This internal calibration check does not replace a real 44 px target accuracy or
false-click test.

### Calibration that adapts to differences in eye detection

In a later fix, a new **18-point, 9-point or precision 25-point calibration** compares
position prediction and jitter for the two-eye average, the left eye and the right eye.
A single-eye method is chosen when it wins the internal comparison score by a margin of
15% and 2 px, and its prediction error at the worst point must not be more than 2 px worse
than the two-eye method. If these conditions are not met, the two-eye average is kept.
This is not an improvement rate or probability for real user accuracy. Eye-closure and
wink detection keep using the state of both eyes.

Existing v2 calibrations are read unchanged and can be used with the same two-eye method.
The new selection feature applies only after you recalibrate in the fixed version. Earlier
files that added only the eye selection are in v3 format and cannot be opened by earlier
apps, so use the same version of the main app, worker and helper.

A manual **9-point calibration** computes a new model from your current eye detection and
posture. An unstable calibration is not saved and the previous file is kept. This fix does
not automatically compensate for coordinate errors caused by head movement or distance
changes, and it does not guarantee real selection accuracy.

### Calibration help for astigmatism, glasses and contact lenses

Turn on **Settings → Basic controls → Calibration help · large targets and longer dwell**,
save the settings, then run the default 18-point, manual 9-point or precision 25-point
calibration. Targets get larger, and the time spent waiting and observing at each point
grows from about 1.4 seconds to 2.4 seconds. The same choice applies to the 18-, 9- and
25-point calibrations. It is off by default. If an existing settings file has no entry for
this option, it is read as off and the other settings are kept.

The app does not diagnose or correct astigmatism. Astigmatism is corrected with glasses,
contact lenses and similar means
([US National Eye Institute](https://www.nei.nih.gov/eye-health-information/eye-conditions-and-diseases/astigmatism)).
If you normally wear glasses or contact lenses, calibrate and use the app wearing them the
same way. This option makes targets easier to see and collects more calibration samples;
it does not treat astigmatism or guarantee better accuracy. The calibration quality check
and stopping input when tracking is lost still apply.

### Face distance and posture

Start at **a comfortable reading distance of about 50–100 cm** between the screen and your
eyes. This is a general monitor placement guideline
([OSHA guidance](https://www.osha.gov/etools/computer-workstations/components/monitors/)),
not a guaranteed distance for webcam gaze tracking or a distance the app measures. Place
the camera in front of your face and check in the preview that both eyes and irises are
marked. Keep the same distance, posture and glasses or lenses during calibration and use,
and if your position changed, run a manual 9-point calibration.

If calibration fails or is cancelled, the guidance stays on screen. Check the reason for
the failure and the current tracking state, then start calibration again. A failed new
calibration does not overwrite the existing file.

The new main app, camera worker and protection helper are all required. With an older
protection helper, the app shows "Video not supported · update required", and the
installed build does not change just because the source changed.

1. Press **Prepare camera**, review and agree to the isolation policy, then approve the
   Windows UAC prompt yourself.
2. A separate preview window opens with the same video used for inference. The camera is
   not opened twice, and eye outlines and irises are drawn on the mirrored video. Left and
   right labels refer to your own eyes.
3. Check **Open / Closed / Waiting for detection**. Eye closure is judged against the
   current calibration threshold and is not a success probability. Green means the tracking
   conditions are met and orange means they are not. Real accuracy must be checked
   separately.
4. While checking your eyes, control is paused and blink/wink candidates are discarded.
   F9 or opening your mouth does not quietly resume from this state. Once your face is
   detected, hide the preview with the main button and start the default 18-point
   calibration.
5. **Hide preview** hides only the video. To stop tracking and capture, use **Turn off
   camera**. On video delay, lost face or exit, the previous video and eye state are
   cleared and the next step is shown.

The preview is local JPEG at up to 320×180 and up to 8 frames per second. It is separate
from the processing and freshness path for numeric gaze observations, so do not read the
preview FPS as a pass for tracking FPS. Raw and preview video are not saved to files or
sent to Jev. Full network privacy, gaze/click and performance acceptance are not complete
yet.

## Running and stopping the existing preview

Extract and keep the whole `GazeMouse` folder from the ZIP. Do not move the EXE on its own.
You can run it without installing Python.

If the ZIP includes `Preview-UI.cmd`, double-click it to open the preview. This uses
`--preview --no-camera`, which turns off capture and real mouse input, and uses a settings
path just for that preview. No administrator rights or UAC approval are needed. You do not
need to run the administrator diagnostic scripts to check the current preview.

To run it from a command line, use the following in the extracted `GazeMouse` folder.

```powershell
.\GazeMouse.exe --preview --no-camera
```

The preview does not send real mouse input. The current camera block also stays in place.
The app starts stopped, so check the window's start button and status message. While
capture is blocked, the start button is disabled. This is not a calibration failure.
Closing the window exits the app. The Jev connection test is a separate online action, so
you do not need to press it when you only want to check the UI.

Compare the `.sha256` file that came with the ZIP with the value computed by this command.

```powershell
Get-FileHash -LiteralPath '.\GazeMouse-0.1.0-Windows-Preview.zip' -Algorithm SHA256
```

If the values differ, do not run it and check the file again. Even if they match, that does
not mean publisher verification, code signing or validated real-use safety.

## Installer preview

`GazeMouse-Setup-0.1.0-Preview.exe` installs for the current user only. The default install
path is recommended. If you are told the install path is too long, choose a shorter folder.
You do not need to run as administrator or change Windows policy to fix it. Check whether an
earlier preview is installed and what settings you saved before you continue, and close the
running app first.

Uninstall from Windows **Settings → Apps → Installed apps → Gaze Mouse Preview →
Uninstall**. Do not assume user settings and the Jev key are deleted automatically. The API
key is stored separately in Credential Manager. Installing and uninstalling repeatedly does
not lift the current camera privacy block. The distributed executables are not code-signed
yet, so if a security warning appears, do not bypass it without checking.

## Calibration and control

In a version where camera use is allowed, follow these steps.

1. Agree to the camera isolation setup notice for this launch and center your face in the
   camera.
2. Press **Start control · 18-point calibration** and look at each of the 18 circles in turn.
   Use **Calibration and status → 9-point calibration** for manual calibration, and
   **Precision calibration · 25 points** for additional precise sampling.
3. When calibration finishes, check the gaze indicator and choose **Start control**.
4. Look at a toolbar button at the screen edge for 0.8 seconds to choose a control mode.
5. If your posture changes or the position drifts, recalibrate with **Calibration and status
   → 9-point calibration**.

Open your mouth for 1 second or longer, or press F9, to pause and resume.
If tracking is lost or video is delayed, input stops and any drag is released.
Control does not resume automatically when your face comes back. If display scaling,
resolution or the monitor setup changes, any calibration, zoom or selection in progress is
cancelled and control stops. If the **Restart required** notice appears, restart the app and
begin again with the **default 18-point calibration**. Control cannot resume with the old
screen coordinates.

Toolbar dwell time builds up only from valid samples while your eyes are open. It stops
building up during eye closure, winks, mouth opening, click signals and input lock, and the
time for a button that has not been chosen yet starts over. A button that is already chosen
is not triggered again by a blink alone. To choose the same button again, look somewhere
else and come back. After lost tracking or a pause, you also need to look away from the
previous button once.

## Clicks and control modes

| Input | Result |
|---|---|
| Two quick blinks | Left-click signal |
| Close both eyes for 1.2 s or longer, then open | Right-click signal |
| Left-click signal in double-click mode | Double click |
| Left-click signal in drag mode | Press the first time, release the next time |
| Scroll mode | Look up or down to scroll, click signal to exit |
| Precision zoom | Look at a spot in the 3× zoomed view and pick it with a click signal |

A normal blink is an eye closure of 80–450 ms, and the two blinks must finish within
700 ms of each other. When a long eye closure starts, any pending left-click candidate is
cancelled. New clicks are locked for 600 ms after a click to reduce repeated misfires.

If you turn on the optional **Wink click**, winking your own left eye is a left-click signal
and winking your own right eye is a right-click signal. Close one eye for 0.12–0.8 seconds
and open it while the other eye stays open. It does not replace the existing blink controls
and is off by default.

A target snapped to by a UI suggestion is chosen with one click gesture after you check the
highlight. Left click is two blinks or, if turned on, a left wink. Right click is a long eye
closure or, if turned on, a right wink. The app does not force a second confirmation even for
important targets such as delete or payment buttons. Whether to click is your decision.
Accuracy is not guaranteed to be perfect, so take extra care with important actions. Just
before the click, the UI state is queried again automatically, and the click is cancelled if
the target, gaze or active window changed or if tracking or the response is stale. To choose
a different target, use **Precision zoom**. Jev never clicks automatically.

## Settings and Jev

Open **Settings** in the sidebar to change the basic controls and Jev help.
In a small window, use the settings button at the bottom. Changes apply only after you press
**Save settings**. After closing Settings, you need to start control again.

Jev is optional. Turn it on after agreeing to send nearby UI names, roles and relative
positions, and registering an API key. The key is stored in Windows Credential Manager and
is never written to the settings file or logs. The connection test button sends only fixed
test candidates. API charges may apply, and a successful connection does not guarantee real
selection accuracy or the 500 ms response limit. The test is also separate from saving
settings.

Camera video, screen captures, face features, document text, input values and the clipboard
are not sent to Jev. UI names can contain personal information, so turn Jev off right away if
you do not want that. The selected/checked state of UI elements and dwell time are managed
locally only. Lost internet, low confidence or a slow response falls back to zoomed precision
selection.

## Troubleshooting

- **Waiting for camera check**: this version's privacy block is active. Recalibrating
  repeatedly does not fix it.
- **Restart required**: the existing coordinates cannot be used because the display setup or
  scaling changed. Restart the app and run the default 18-point calibration. Until you
  restart, control, calibration and zoom are disabled.
- Lost tracking: stop, check the lighting and your posture, then resume. Recalibrate if needed.
- Button release failure: control stays stopped. Wait a moment and try again with **Start
  control**. The app allows new input only after confirming the previous button was
  released. An input controller that has exited is not resumed.
- Input error: if a move, click, drag, scroll or mode switch fails, control stops. It does not
  resume automatically even when tracking returns to normal, so check the status message and
  try again with **Start control**.
- Jev connection failure: check the sending consent and the key, or turn Jev off and use
  precision zoom.
- Isolation cleanup error: input and restart are blocked. Keep the local cleanup record that
  is shown, and do not remove Windows permissions or profiles yourself.

### Cleanup retry in the development source (not in existing release files)

While the authenticated connection to the protection helper is kept, the main screen shows
**Check cleanup / Retry cleanup**. This button only asks for cleanup of the existing worker,
policy and isolation resources, and does not resume capture or control. The button is
disabled while it runs. F9 and face gestures do not trigger a retry. Even when cleanup is
confirmed, the camera and control do not resume automatically.

If the error says the connection was lost or the record needs review, this button cannot
recover it. Keep the related records in `GazeMouse/CameraState` in the install area and in
the local `camera-isolation` folder. Do not force-quit the protection helper or worker, and
do not delete profiles, permissions or rules yourself. This guidance does not lift the
current capture block or approve new system changes, capture or real input.

In later development source, if the app connection ends while the protection helper is still
running and cleanup is incomplete, a separate Windows **Isolation cleanup check** window is
offered. The default choice is **Cancel**, and **Retry** only asks for cleanup of resources
held by that helper. It does not resume capture or control. If you cancel or recovery is not
possible, the helper and records are kept and need review. This is not a recovery feature for
when the helper itself has exited, and it is not included in existing executables.

A single monitor on Windows 11 x64 is supported first. Sign-in and UAC security screens, and
apps running with higher administrator rights, cannot be controlled. The ZIP's SHA256 is for
checking for corruption and does not replace publisher verification or validated real-use
safety.

The project's own MIT terms are in `LICENSE`, and the original texts for the bundled
libraries are in `THIRD-PARTY-NOTICES.md` and `THIRD_PARTY_LICENSES`. If
`DEPENDENCY-REVIEW.md` is included, also check that candidate's notice review scope and the
remaining distribution conditions. The project's MIT terms do not apply to every external
library.
