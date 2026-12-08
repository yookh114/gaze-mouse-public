"""Frozen protection entrypoint; not the GUI and never a general Python runner."""

from gaze_mouse.protection_host import main

if __name__ == "__main__":
    raise SystemExit(main())
