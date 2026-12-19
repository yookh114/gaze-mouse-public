# Gaze Mouse · Windows developer preview

**English** · [한국어](README.ko.md)

Gaze Mouse is a Windows 11 app that controls the mouse pointer with your eyes, using
a laptop webcam. It tracks your gaze with MediaPipe and a per-user calibration, and
turns blinks, winks and short gestures into clicks. **Jev** is an optional online helper
that suggests the intended button or link when several small targets are close together.

> **Experimental preview.** Real-world gaze accuracy, false-click rate, latency and the
> network privacy guarantees have not passed validation yet. Always confirm the green
> gaze indicator before you start control. There is no published GitHub Release yet.

![Development UI showing the camera, calibration and control steps](docs/images/ui-overview-20261103.png)

*Rendered without a camera or real input. See [UI review and limits](docs/UI-REHEARSAL.md).*

## Features

- **Calibration:** 18-point default calibration before control starts, 9-point manual
  recalibration, and an optional 25-point precision calibration. The more flexible model
  is used only when it clearly lowers validation error without making the worst point worse.
- **Calibration help:** large targets with longer dwell, distance and glasses/contacts
  guidance, and clear failure or cancel states.
- **Optional personal gaze training:** about 7 minutes of eye and head movement samples
  build a local model that is saved only if it beats the baseline on separate test points
  and you choose to keep it. See [Personal training](docs/PERSONAL-TRAINING.md).
- **Clicks:** double blink for left click, long eye close for right click, and optional
  **wink click**.
- **Mouse actions:** click, double click, drag, scroll and 3× precision zoom.
- **Local camera preview:** shows eye and iris positions and left/right eye open state.
  Preview video is never saved or sent anywhere.
- **Nearby target detection:** up to 8 nearby UI candidates through Windows UI Automation,
  with local selection when the target is clear and optional Jev help when it is not.
- **Safety:** input stops when face tracking is lost, F9 pauses and resumes, and the
  Jev API key is stored in Windows Credential Manager.

## Controls

The app always starts paused. Look at a toolbar button for 0.8 s to choose a mode.

| Input | Action |
|---|---|
| Two quick blinks | Left click |
| Close both eyes for 1.2 s or longer, then open | Right click |
| Open mouth for 1 s / F9 | Pause or resume |
| Double-click mode | The next left-click signal becomes a double click |
| Drag mode | First click signal presses, the next one releases |
| Scroll mode | Look up or down to scroll, click signal to exit |
| Precision zoom | Look at the zoomed area and use the click signal to pick the real spot |

### Wink click

Turn it on from the toolbar (**Wink click: off**) or in Settings. Blink and long-close
clicks keep working. The setting is saved for the next launch.

- Wink your own **left eye** and open it for a left click.
- Wink your own **right eye** and open it for a right click.
- A wink is a 0.12 to 0.8 s close while the other eye stays open.
- If both eyes close, the wink is cancelled and normal blink detection applies.
- The pointer is held still during a wink, with a 0.6 s debounce.
- Off by default. Try it in preview mode first to check left/right detection.

## Getting started

1. Accept the first-run isolation setup, then center your face in the camera.
2. Choose **Start control · 18-point calibration**. Use **9-point calibration** for a manual
   recalibration, or **Calibration and status → Precision · 25 points** for denser sampling.
3. After calibration, check the green gaze indicator and choose **Start control**.
4. If your posture or position changes, recalibrate with **Calibration and status → 9-point
   calibration**.

Camera use requires matching versions of the main app, the camera worker and the
protection helper, in-app consent, and direct approval from a Windows administrator.
If face tracking is lost, frames are late, or the app exits, input stops and any pressed
button is released. Control does not resume automatically. Restart the app after changing
display scaling or resolution.

For a first walkthrough, read the [user guide](docs/USER-GUIDE.en.md).

## Jev (optional online help)

Jev is off by default. Tracking, zoom and all mouse features work without an API key.
To turn it on, open Settings, agree to send nearby button and link names with their
relative positions, and enter an API key.

What is sent and what is not:

- **Sent:** temporary candidate IDs, names, roles and relative positions of up to 8 nearby
  buttons or links. Button and link names can contain personal information.
- **Never sent:** camera video, screenshots, text field values, clipboard contents, or
  Windows UI Automation runtime IDs.
- Jev only highlights a suggestion. You confirm it with one click gesture, and nothing is
  clicked automatically.
- Just before clicking, the UI is checked again. If the target, gaze or window changed,
  the click is cancelled.
- Results that arrive after 500 ms, or after the gaze or UI moved, are discarded and the
  app falls back to precision zoom.

**Jev extended help** (separate opt-in) can also suggest a click type, warn about delete,
payment, submit or exit actions, and recommend zoom when confidence is below 0.80. It
never changes the mode for you and never blocks a click.

You can test the connection without a camera using **Test Jev connection**. API charges
may apply. See [First test](docs/FIRST-TEST.md). API contract:
[TypeSafe quickstart](https://docs.typesafe.ai/introduction/quickstart).

## Run from source

Requires **Python 3.14.7 or later, below 3.15**, on Windows 11 x64.

```powershell
py -3.14 -m venv .venv314
.venv314\Scripts\python.exe -m pip install -r requirements-dev.lock
.venv314\Scripts\python.exe -m pip install --no-deps -e .
.venv314\Scripts\python.exe scripts/download_model.py
.venv314\Scripts\python.exe -m gaze_mouse --preview
```

`--preview` never sends real mouse input. To try real control, run without it, calibrate,
and choose **Start control**.

From a build folder (keep the whole folder together):

```powershell
.\dist\GazeMouse\GazeMouse.exe --preview
```

## Test and build

```powershell
New-Item -ItemType Directory -Force work
.venv314\Scripts\python.exe -m pytest -q --basetemp=work/test-local
.venv314\Scripts\python.exe -m gaze_mouse --smoke-test
.venv314\Scripts\python.exe -m gaze_mouse --self-test --report work/self-test.json
.venv314\Scripts\python.exe scripts/check_version.py
.\scripts\build.ps1
.\scripts\verify-build.ps1
```

- `--smoke-test` opens the app for 2 seconds without a camera or real input.
- `--self-test` checks the model SHA-256, Windows UI Automation, the camera worker files
  and a mocked Jev backend. It does not use the camera, run MediaPipe inference, make
  network calls or read a stored API key.
- `scripts/verify-build.ps1` (PowerShell 7) checks the built EXE, model hash and required
  files. Add `-PreflightOnly` to check files only.
- The build creates a folder-based EXE. With Inno Setup 6 installed,
  `ISCC.exe scripts/installer.iss` creates an installer. The build stops if the versions in
  `pyproject.toml` and the installer script differ.
- `scripts/package_preview.py` creates a portable ZIP with a SHA-256 file. It refuses to
  package a folder that contains settings, profiles, recordings, logs or secrets.

GitHub Actions runs the tests on Windows and has a manual preview build workflow that
builds, installs, self-tests and uninstalls the app.

## Limitations

- Windows 11 x64 and the primary monitor only. UAC prompts, the sign-in screen and
  elevated windows are not supported.
- Gaze features are 8-dimensional: 4 relative iris positions, face yaw/pitch/roll and face
  size. The FaceLandmarker validity flag is not a gaze accuracy probability.
- Real-world accuracy, long-term use, Jev's real benefit and installer updates are not
  validated yet.
- Auto-start and a signed installer are future work.
- Before a public Windows release, the Qt/PySide6 and other third-party license terms
  must be reviewed and the required notices included.

## Documentation

The user guide and privacy notes are in English. Other detailed documents are currently in Korean.

- [User guide](docs/USER-GUIDE.en.md) · [Gaze accuracy](docs/GAZE-ACCURACY.md) ·
  [Privacy](docs/PRIVACY.en.md) · [Validation](docs/VALIDATION.md)
- [Release status](docs/RELEASE.md) · [Roadmap](ROADMAP.md) · [Changelog](CHANGELOG.md)
- [Development](DEVELOPMENT.md) · [Contributing](CONTRIBUTING.md) ·
  [Dependency review](docs/DEPENDENCY-REVIEW.md)

## License

The source code is released under the [MIT License](LICENSE), © 2026 yookh114.
Bundled third-party libraries follow their own licenses; their notices and license copies
are kept in [`third_party/`](third_party/).
