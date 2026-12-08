"""Owned parent to terminate during a synthetic protocol test; no Windows setting writes."""

import json
import subprocess
import sys
import time
from pathlib import Path

from gaze_mouse import wfp_guard

state_path = Path(sys.argv[1])
child = Path(__file__).with_name("wfp_guard_child.py")
native_popen = subprocess.Popen


def start_fixture(command, **kwargs):
    bootstrap = (
        "import runpy, sys; sys.path.insert(0, sys.argv.pop(1)); "
        "runpy.run_path(sys.argv.pop(1), run_name='__main__')"
    )
    return native_popen(
        [command[0], "-I", "-S", "-c", bootstrap, command[5], str(child), str(state_path), "5"],
        **kwargs,
    )


wfp_guard.subprocess.Popen = start_fixture
guard = wfp_guard.RecoveryGuard(timeout=5)
guard.start(
    {
        "original_value": 0,
        "original_keywords": 3,
        "restore_collection": True,
        "restore_keywords": True,
    }
)
state_path.write_text(
    json.dumps({"collection": 1, "keywords": 7, "restores": []}), encoding="utf-8"
)
print("parent-ready", flush=True)
time.sleep(20)
guard.close()
