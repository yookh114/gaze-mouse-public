@echo off
setlocal
set "GAZE_MOUSE_APP=%ProgramW6432%\GazeMouse\Protection\GazeMouse.exe"
if not defined ProgramW6432 set "GAZE_MOUSE_APP=%ProgramFiles%\GazeMouse\Protection\GazeMouse.exe"
if not exist "%GAZE_MOUSE_APP%" (
    echo Gaze Mouse is not installed at:
    echo "%GAZE_MOUSE_APP%"
    echo Install the camera protection preview first.
    pause
    exit /b 1
)
start "" "%GAZE_MOUSE_APP%" --no-camera
