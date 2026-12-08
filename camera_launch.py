import sys
import time

if "--startup-timing" in sys.argv:
    print(f"GAZE_STARTUP python_entry {time.monotonic():.6f}", file=sys.stderr, flush=True)

from gaze_mouse.camera_host import main

if __name__ == "__main__":
    main()
